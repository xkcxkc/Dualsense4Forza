"""在独立线程中处理实时遥测、回放和手柄反馈。"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Event, Lock, RLock, Thread
from time import monotonic

from ..config import car_profiles, paths, preferences
from ..config.settings import Settings
from ..dualsense import DualSenseHID, VCMAudioOutput, adaptive_trigger
from ..physics import CarDynoSnapshot, HapticsMapper, HapticState, Impulse, ShiftAdvisor, TriggerMapper
from ..telemetry import (
    CSVReplaySource, DeltaTracker, GameProcessWatcher, SessionInfo, TelemetryFrame,
    TelemetryRecorder, UDPForwarder, UDPListener,
)

log = logging.getLogger(__name__)
_ZERO = (0.0, 0.0, 0.0, 0.0)
_VCM_KEEPALIVE_ACTIVE_S = 0.20
_VCM_KEEPALIVE_IDLE_S = 2.0
_VCM_PEDAL_REASSERT_DELAY_S = 0.06


@dataclass(frozen=True)
class TracePoint:
    t: float
    accel: float
    brake: float
    steer: float
    macro: float
    micro: float


@dataclass
class LiveSnapshot:
    armed: bool = False
    running: bool = False
    game_running: bool = False
    receiving_udp: bool = False
    udp_hz: float = 0.0
    replay_active: bool = False
    replay_paused: bool = False
    replay_progress: float = 0.0
    replay_path: str = ""
    replay_speed: float = 1.0

    hid_connected: bool = False
    hid_transport: str = ""
    hid_serial: str = ""
    vcm_running: bool = False
    vcm_mode: str = ""
    vcm_device: str = ""
    hid_rumble_fallback: bool = False

    is_race_on: bool = False
    car_ordinal: int = 0
    car_pi: int = 0
    track_ordinal: int = 0
    speed_kmh: float = 0.0
    gear: int = 0
    rpm: float = 0.0
    max_rpm: float = 0.0
    observed_max_rpm: float = 0.0
    accel: int = 0
    brake: int = 0
    steer: int = 0
    lap_number: int = 0
    current_lap_time: float = 0.0
    last_lap_time: float = 0.0
    best_lap_time: float = 0.0

    tire_slip_ratios: tuple[float, float, float, float] = _ZERO
    tire_temps: tuple[float, float, float, float] = _ZERO
    tire_wear: tuple[float, float, float, float] = _ZERO
    wheel_curb: tuple[float, float, float, float] = _ZERO
    front_lock_l: float = 0.0
    front_lock_r: float = 0.0
    rear_slip_l: float = 0.0
    rear_slip_r: float = 0.0
    oversteer_index: float = 0.0
    macro_left: float = 0.0
    macro_right: float = 0.0
    micro_left: float = 0.0
    micro_right: float = 0.0
    l2_label: str = "IDLE"
    r2_label: str = "IDLE"
    l2_intensity: float = 0.0
    r2_intensity: float = 0.0
    shift_cue_active: bool = False
    shift_optimal_rpm: float = 0.0

    delta_has_ref: bool = False
    delta_s: float = 0.0
    delta_trend: float = 0.0
    ref_lap_time_s: float = 0.0
    lap_progress: float = 0.0
    max_tire_temp_f: float = 0.0
    active_car_ordinal: int = 0
    car_profile_custom: bool = False
    settings_revision: int = 0

    recording: bool = False
    record_rows: int = 0
    record_duration_s: float = 0.0
    record_path: str = ""
    dyno: CarDynoSnapshot | None = None
    trace: list[TracePoint] = field(default_factory=list)
    last_error: str = ""


def _wheels(frame, prefix):
    return tuple(getattr(frame, f"{prefix}_{wheel}") for wheel in ("fl", "fr", "rl", "rr"))


def _unit(value):
    return min(1.0, max(0.0, value))


def _shift_led_mask(rpm: float, target_rpm: float, gear: int, cue_active: bool, now: float) -> int:
    """Map RPM approaching optimal shift point to the 5 bottom white DualSense player LEDs."""
    if target_rpm <= 0.0 or not (1 <= gear <= 10):
        return 0x00
    p = _unit((rpm / target_rpm - 0.78) / 0.22)
    if cue_active or p >= 0.99:
        return 0x1F if (int(now * 10.0) % 2 == 0) else 0x00
    n = min(5, max(0, int(p * 5.0 + 0.9999)))
    return (1 << n) - 1


class RuntimeEngine:
    def __init__(self, settings: Settings, hid_backend=None, vcm_backend=None,
                 watcher=None, listener_factory=None):
        s = self.settings = settings
        self.hid = hid_backend if hid_backend is not None else DualSenseHID(
            enable_startup_pulse=s.enable_startup_pulse, enable_reconnect=s.enable_reconnect,
            reconnect_interval_s=s.reconnect_interval_s, controller_lock_serial=s.controller_lock_serial)
        self.vcm = vcm_backend if vcm_backend is not None else VCMAudioOutput(s.audio_device_name)
        self._watcher = watcher if watcher is not None else GameProcessWatcher()
        self._factory = listener_factory
        self._forwarder = UDPForwarder(s.udp_forward_targets, s.udp_forward_enabled,
                                       ignore_port=s.udp_port, ignore_host=s.udp_host)
        self._listener = None
        self._binding = None
        self._retry_bind = 0.0
        self._recorder = TelemetryRecorder(s.recordings_dir, s.record_min_seconds, enabled=s.auto_record)
        self._advisor = ShiftAdvisor()
        self._delta = DeltaTracker()
        self._base_tuning = car_profiles.snapshot_tuning(s)
        self._active_car_ordinal = 0
        self._car_profile_custom = False
        self._settings_revision = 0
        self._haptics = HapticsMapper()
        self._triggers = TriggerMapper()
        self._replay = CSVReplaySource()
        self._generation = 0
        self._lock = RLock()
        self._view_lock = Lock()
        self._snapshot = LiveSnapshot()
        self._trace = deque(maxlen=240)
        self._packets = deque()
        self._stop = Event()
        self._thread = self._audio_thread = self._test_thread = None
        self._test_cancel = None
        self._armed = self._user_disarmed_session = self._game = False
        self._active = False
        self._prev_triggers = None
        self._prev_leds: int | None = None
        self._prev_pedal_edges: tuple[bool, bool] | None = None
        self._mode_key = None
        self._device = s.audio_device_name
        self._next_audio = self._next_mode = self._next_watch = 0.0
        self._last_time = self._next_dyno = 0.0

    def _publish(self, **changes):
        with self._view_lock:
            self._snapshot = replace(self._snapshot, **changes)

    def get_snapshot(self) -> LiveSnapshot:
        with self._view_lock:
            return replace(self._snapshot, trace=list(self._trace))

    def _error(self, exc):
        log.exception("运行时错误")
        self._publish(last_error=str(exc))

    def start(self):
        with self._lock:
            if self._thread is not None:
                return
            if self._stop.is_set():
                self._forwarder.set_targets(self.settings.udp_forward_targets,
                                            self.settings.udp_forward_enabled,
                                            ignore_port=self.settings.udp_port,
                                            ignore_host=self.settings.udp_host)
                self._next_watch = self._next_audio = self._retry_bind = 0.
            self._stop.clear()
            self.hid.open()
            self._neutral()
            self._publish(running=True)
            self._thread = Thread(target=self._loop, name="FM8", daemon=True)
            self._thread.start()

    def stop(self):
        if self._stop.is_set() and self._thread is None:
            return
        self._stop.set()
        with self._lock:
            self._neutral()
        for thread in (self._thread, self._audio_thread, self._test_thread):
            if thread:
                thread.join()
        with self._lock:
            for close in (self._recorder.close, self._advisor.save, self._delta.save, self.vcm.stop,
                          self.hid.close, self._close_listener, self._forwarder.close):
                try:
                    close()
                except Exception as exc:
                    self._error(exc)
            self._thread = None
            self._game = self._armed = self._user_disarmed_session = False
            self._replay.close()
            self._packets.clear()
            self._status()
            self._publish(running=False, is_race_on=False)

    def _neutral(self):
        if self._test_cancel:
            self._test_cancel.set()
            self._test_cancel = None
        self.hid.reset_neutral()
        self.vcm.silence()
        self._haptics.reset()
        self._triggers.reset()
        self._active = False
        self._prev_triggers = self._prev_leds = self._mode_key = None
        self._prev_pedal_edges = None
        self._publish(macro_left=0., macro_right=0., micro_left=0., micro_right=0.,
                      front_lock_l=0., front_lock_r=0., rear_slip_l=0., rear_slip_r=0.,
                      oversteer_index=0., l2_label="IDLE", r2_label="IDLE",
                      l2_intensity=0., r2_intensity=0., shift_cue_active=False,
                      hid_rumble_fallback=False)

    def set_armed(self, armed: bool, user_initiated: bool = True):
        with self._lock:
            if user_initiated:
                self._user_disarmed_session = not armed
            if not armed and (self._armed or self._test_cancel):
                self._neutral()
            self._armed = armed
            self._publish(armed=armed)

    def toggle_armed(self) -> bool:
        with self._lock:
            self.set_armed(not self._armed)
            if self._armed and self._audio_ready():
                self._mode(monotonic())
                self.vcm.push_impulses([Impulse("shift_cue", .35, .35, 215., 65.)])
            return self._armed

    def _audio_ready(self):
        return (self.settings.enable_vcm_audio and self.hid.connected
                and self.hid.transport == "USB" and self.vcm.running)

    def _mode(self, now):
        audio = self._audio_ready() and (self._armed or self._test_cancel is not None)
        spk = self.settings.enable_shift_speaker_beep
        key = (self.hid.connected, self.hid.transport, getattr(self.hid, "dev_serial", ""), audio, spk)
        if key != self._mode_key or (audio and now >= self._next_mode):
            if audio or (self._mode_key and self._mode_key[3]):
                if audio and key == self._mode_key:
                    self.hid.set_audio_haptics_mode(True, force=True, speaker_enabled=spk)
                else:
                    self.hid.set_audio_haptics_mode(audio, speaker_enabled=spk)
            if key != self._mode_key:
                self._prev_triggers = None
            self._mode_key = key
            interval = _VCM_KEEPALIVE_ACTIVE_S if self._active else _VCM_KEEPALIVE_IDLE_S
            self._next_mode = now + interval

    def _service_audio(self, now):
        if self._audio_thread and self._audio_thread.is_alive():
            return
        name = self.settings.audio_device_name
        wanted = self.settings.enable_vcm_audio and self.hid.transport == "USB"
        if name == self._device and (wanted == self.vcm.running or now < self._next_audio):
            return
        self._next_audio = now + 3

        def configure():
            try:
                if not wanted or name != self._device:
                    self.vcm.stop()
                if name != self._device:
                    self.vcm.set_device_name(name)
                    self._device = name
                if wanted and not self._stop.is_set():
                    self.vcm.start()
            except Exception as exc:
                self._error(exc)

        self._audio_thread = Thread(target=configure, name="VCM", daemon=True)
        self._audio_thread.start()

    def _status(self):
        r, rec = self._replay, self._recorder
        hz = 0.0
        if len(self._packets) > 1:
            hz = (len(self._packets) - 1) / max(.001, self._packets[-1] - self._packets[0])
        self._publish(
            armed=self._armed, game_running=self._game, receiving_udp=bool(self._packets),
            udp_hz=hz, replay_active=r.loaded, replay_path=str(r.path or ""),
            replay_speed=r.speed, replay_paused=r.paused, replay_progress=r.progress,
            hid_connected=self.hid.connected, hid_transport=self.hid.transport,
            hid_serial=getattr(self.hid, "dev_serial", ""), vcm_running=self.vcm.running,
            vcm_mode=getattr(self.vcm, "mode", ""), vcm_device=getattr(self.vcm, "device_label", ""),
            recording=rec.recording, record_rows=rec.current_rows,
            record_duration_s=rec.current_duration_s, record_path=str(rec.current_path or ""))

    def _close_listener(self):
        if self._listener is not None:
            self._listener.close()
            self._listener = None

    def _listen(self, now):
        s = self.settings
        binding = (s.udp_host, s.udp_port, s.packet_format)
        if binding != self._binding:
            self._close_listener()
            self._binding = binding
            self._retry_bind = 0.
        if self._listener is None and now >= self._retry_bind:
            self._retry_bind = now + 3
            self._listener = self._factory() if self._factory is not None else UDPListener(
                s.udp_host, s.udp_port, min(.2, max(.1, s.udp_timeout)), s.packet_format, self._forwarder)
        return self._listener

    def _loop(self):
        while not self._stop.is_set():
            try:
                now = monotonic()
                with self._lock:
                    if now >= self._next_watch:
                        self._next_watch = now + .5
                        game = self._watcher.is_game_running()
                        if self._game and not game:
                            self._user_disarmed_session = False
                        self._game = game
                    if (self._game and not self._armed and self.settings.auto_arm_on_game
                            and not self._user_disarmed_session):
                        self.set_armed(True, False)
                    self._service_audio(now)
                    self._mode(now)
                    generation = self._generation
                    replay = self._replay.loaded
                    listener = None if replay else self._listen(now)
                # 阻塞收包时允许界面立即切换来源或进入待机。
                frame = None
                if listener is not None:
                    frame, _ = listener.recv_frame()
                with self._lock:
                    if self._stop.is_set() or generation != self._generation:
                        continue
                    now = monotonic()
                    if replay:
                        frame = self._replay.next_frame(now)
                        if frame is None and not self._replay.loop and self._replay.progress >= 1:
                            self.stop_replay()
                    elif frame is not None:
                        self._packets.append(now)
                        while self._packets[0] < now - 1:
                            self._packets.popleft()
                    elif self._packets and now - self._packets[-1] > .5:
                        self._packets.clear()
                        if self._active:
                            self._neutral()
                        self._publish(is_race_on=False)
                    if frame is not None:
                        self._process(frame, now, replay)
                    self._status()
                if frame is None:
                    self._stop.wait(.004 if replay or listener else .1)
            except Exception as exc:
                with self._lock:
                    self._error(exc)
                    if self._active:
                        self._neutral()
                self._stop.wait(.1)

    def _process(self, f: TelemetryFrame, now: float, replay: bool):
        s = self.settings
        if f.car_ordinal > 0 and f.car_ordinal != self._active_car_ordinal:
            self._active_car_ordinal = f.car_ordinal
            if s.auto_car_profiles:
                override = car_profiles.get_car(f.car_ordinal)
                if override is not None:
                    car_profiles.apply_tuning(s, override)
                    self._car_profile_custom = True
                else:
                    car_profiles.apply_tuning(s, self._base_tuning)
                    self._car_profile_custom = False
                self._settings_revision += 1
        if (not replay and not self._armed and f.is_race_on and s.auto_arm_on_game
                and not self._user_disarmed_session):
            self.set_armed(True, False)
        dt = min(.1, now - self._last_time) if self._last_time else 1 / 60
        self._last_time = now
        cue = self._advisor.update(f, s, dt)
        delta = self._delta.update(f, allow_save=not replay)
        if not replay and s.auto_record:
            self._recorder.push(f)
        pi = f.car_performance_index
        dyno = self._snapshot.dyno
        if (now >= self._next_dyno or dyno is None or (replay and self._replay.progress >= 1) or
                (dyno.car_ordinal, dyno.car_pi) != (f.car_ordinal, pi)):
            dyno = self._advisor.get_snapshot(f.car_ordinal, pi)
            self._next_dyno = now + .2

        state, out, fallback = HapticState(), None, False
        if self._armed and f.is_race_on:
            if self._test_cancel:
                self._neutral()
            self._active = True
            pedals = (f.accel >= 30, f.brake >= 30)
            if (self._prev_pedal_edges is not None and pedals != self._prev_pedal_edges
                    and self._audio_ready()):
                self._next_mode = min(self._next_mode, now + _VCM_PEDAL_REASSERT_DELAY_S)
            self._prev_pedal_edges = pedals
            self._mode(now)
            state = self._haptics.update(f, s, dt, cue)
            out = self._triggers.update(f, s, now, cue)
            pair = out.l2_frame, out.r2_frame
            if pair != self._prev_triggers:
                self.hid.set_triggers(*pair)
                self._prev_triggers = pair
            opt_rpm = dyno.gear_shift_rpms.get(f.gear, 0.0)
            target_rpm = opt_rpm if opt_rpm > 0.0 else (dyno.observed_max_rpm or f.max_rpm) * 0.92
            led_mask = _shift_led_mask(f.rpm, target_rpm, f.gear, bool(cue), now)
            if led_mask != self._prev_leds:
                self.hid.set_player_leds(led_mask)
                self._prev_leds = led_mask
            if self._audio_ready():
                self.vcm.update_state(state)
            elif s.vcm_fallback_hid_rumble:
                fallback = True
                self.hid.set_hid_rumble(max(state.macro_left, state.macro_right),
                                        max(state.micro_left, state.micro_right))
        elif self._active:
            self._neutral()

        point = TracePoint(now, _unit(f.accel / 255), _unit(f.brake / 255),
                           max(-1., min(1., f.steer / 127)),
                           _unit(max(state.macro_left, state.macro_right)),
                           _unit(max(state.micro_left, state.micro_right)))
        with self._view_lock:
            self._trace.append(point)
            self._snapshot = replace(
                self._snapshot, is_race_on=f.is_race_on, car_ordinal=f.car_ordinal,
                car_pi=pi, track_ordinal=f.track_ordinal, speed_kmh=f.speed_kmh,
                gear=f.gear, rpm=f.rpm, max_rpm=f.max_rpm, observed_max_rpm=dyno.observed_max_rpm,
                accel=f.accel, brake=f.brake, steer=f.steer, lap_number=f.lap_number,
                current_lap_time=f.current_lap_time, last_lap_time=f.last_lap_time,
                best_lap_time=f.best_lap_time, tire_slip_ratios=_wheels(f, "tire_slip_ratio"),
                tire_temps=_wheels(f, "tire_temp"), tire_wear=_wheels(f, "tire_wear"),
                wheel_curb=_wheels(f, "wheel_on_rumble_strip"),
                front_lock_l=state.front_lock_l, front_lock_r=state.front_lock_r,
                rear_slip_l=state.rear_slip_l, rear_slip_r=state.rear_slip_r,
                oversteer_index=state.oversteer_index, macro_left=state.macro_left,
                macro_right=state.macro_right, micro_left=state.micro_left, micro_right=state.micro_right,
                l2_label=out.l2_label if out else "IDLE", r2_label=out.r2_label if out else "IDLE",
                l2_intensity=out.l2_intensity if out else 0., r2_intensity=out.r2_intensity if out else 0.,
                shift_cue_active=bool(out and cue), shift_optimal_rpm=dyno.gear_shift_rpms.get(f.gear, 0.),
                delta_has_ref=delta.has_ref, delta_s=delta.delta_s, delta_trend=delta.delta_trend,
                ref_lap_time_s=delta.ref_lap_time_s, lap_progress=delta.lap_progress,
                max_tire_temp_f=max(f.tire_temp_fl, f.tire_temp_fr, f.tire_temp_rl, f.tire_temp_rr),
                active_car_ordinal=self._active_car_ordinal,
                car_profile_custom=self._car_profile_custom,
                settings_revision=self._settings_revision,
                dyno=dyno, hid_rumble_fallback=fallback)

    def _change_source(self):
        self._generation += 1
        self._neutral()
        self._packets.clear()
        self._last_time = self._next_dyno = 0.
        self._publish(is_race_on=False)
        self._status()

    def start_replay(self, csv_path: Path | str, speed: float = 1.0, loop: bool = False) -> int:
        source = CSVReplaySource()
        count = source.load(csv_path)
        if not count:
            return 0
        source.set_speed(speed)
        source.set_loop(loop)
        with self._lock:
            self._recorder.stop()
            self._replay = source
            self._change_source()
        return count

    def stop_replay(self):
        with self._lock:
            if self._replay.loaded:
                self._replay.close()
                self._change_source()

    def set_replay_paused(self, paused: bool):
        with self._lock:
            if self._replay.loaded:
                self._replay.set_paused(paused)
                if paused and self._active:
                    self._neutral()
                self._status()

    def set_replay_speed(self, speed: float):
        with self._lock:
            self._replay.set_speed(speed)
            self._status()

    def seek_replay(self, progress_0_to_1: float):
        with self._lock:
            if self._replay.loaded:
                self._replay.seek(round(_unit(progress_0_to_1) * (self._replay.total_frames - 1)))
                self._change_source()

    def seed_dyno_from_csv(self, csv_path: Path | str) -> int:
        with self._lock:
            # 读取大型 CSV 时不能让手柄持续输出上一帧的效果。
            if self._active or self._test_cancel:
                self._neutral()
            self._next_dyno = 0.
            count = self._advisor.seed_from_csv(csv_path)
            dyno = self.get_dyno_snapshot()
            if dyno:
                self._publish(dyno=dyno, observed_max_rpm=dyno.observed_max_rpm)
            return count

    def get_dyno_snapshot(self, car_ordinal: int = 0, car_pi: int = 0) -> CarDynoSnapshot | None:
        with self._lock:
            if not car_ordinal:
                car_ordinal, car_pi = self._snapshot.car_ordinal, self._snapshot.car_pi
            return self._advisor.get_snapshot(car_ordinal, car_pi) if car_ordinal else None

    def recordings_dir(self) -> Path:
        return Path(self.settings.recordings_dir or paths.RECORDINGS_DIR)

    def recent_sessions(self, limit: int = 50) -> list[SessionInfo]:
        return self._recorder.recent_sessions(limit)

    def apply_settings_live(self):
        s = self.settings
        self._forwarder.set_targets(s.udp_forward_targets, s.udp_forward_enabled,
                                    ignore_port=s.udp_port, ignore_host=s.udp_host)
        with self._lock:
            self._recorder.set_output_dir(s.recordings_dir)
            self._recorder.set_min_seconds(s.record_min_seconds)
            self._recorder.set_enabled(s.auto_record)
            self.hid.set_reconnect_enabled(s.enable_reconnect)
            self.hid.set_reconnect_interval(s.reconnect_interval_s)
            self.hid.set_selection(s.controller_lock_serial)
            if self._active:
                self._neutral()
            self._next_audio = 0.
            self._generation += 1
            if self._thread:
                self._service_audio(monotonic())

    def refresh_base_tuning(self):
        with self._lock:
            self._base_tuning = car_profiles.snapshot_tuning(self.settings)

    def save_tuning_for_active_car(self):
        with self._lock:
            if self.settings.auto_car_profiles and self._active_car_ordinal > 0:
                car_profiles.save_car(self._active_car_ordinal, self.settings)
                self._car_profile_custom = True
                self._publish(active_car_ordinal=self._active_car_ordinal, car_profile_custom=True)
            else:
                self._base_tuning = car_profiles.snapshot_tuning(self.settings)
                preferences.save(self.settings)

    def reset_active_car_profile(self):
        with self._lock:
            if self._active_car_ordinal > 0:
                car_profiles.delete_car(self._active_car_ordinal)
            car_profiles.apply_tuning(self.settings, self._base_tuning)
            self._car_profile_custom = False
            self._settings_revision += 1
            self._publish(
                active_car_ordinal=self._active_car_ordinal,
                car_profile_custom=False,
                settings_revision=self._settings_revision,
            )
        self.apply_settings_live()

    def seed_delta_from_csv(self, csv_path: Path | str) -> bool:
        with self._lock:
            if self._active or self._test_cancel:
                self._neutral()
            return self._delta.seed_from_csv(csv_path)

    def reset_defaults(self):
        preferences.reset(self.settings)
        self.refresh_base_tuning()
        self.apply_settings_live()

    def test_effect(self, kind: str):
        if kind not in ("macro", "micro", "shift_cue", "l2_micro"):
            raise ValueError(f"未知测试效果：{kind}")
        with self._lock:
            if self._active or self._stop.is_set():
                return
            self._neutral()
            cancel = self._test_cancel = Event()
            self._mode(monotonic())
            self._test_thread = Thread(target=self._desk_test, args=(kind, cancel), daemon=True)
            self._test_thread.start()

    def _desk_test(self, kind, cancel):
        try:
            steps = 11 if kind == "micro" else 4 if kind == "shift_cue" else 2
            for step in range(steps):
                with self._lock:
                    if cancel.is_set():
                        return
                    if kind == "l2_micro":
                        off = adaptive_trigger.off()
                        s = self.settings
                        amp = max(1, min(int(s.l2_max_amp), 1 if s.l2_mode == "micro_hf_anti_bounce" else 2))
                        freq = max(32, min(68, int(s.l2_freq_prelock)))
                        start_z = 2 if s.l2_mode == "micro_hf_anti_bounce" else 1
                        left = adaptive_trigger.vibrate_zones(amp=amp, freq=freq, start_zone=start_z, wall_zones=0)
                        self.hid.set_triggers(off if step else left, off)
                        delay = 0. if step else .6
                    elif not self._audio_ready():
                        return
                    elif kind == "micro":
                        pan = step / 10
                        lvl = min(1.2, 0.58 * self.settings.micro_gain)
                        self.vcm.update_state(HapticState(
                            micro_left=lvl * (1 - pan), micro_right=lvl * pan,
                            micro_freq_left=200., micro_freq_right=200.,
                            micro_grit_left=.85, micro_grit_right=.85))
                        delay = .05
                    elif kind == "macro":
                        hi = min(1.2, 0.78 * self.settings.macro_gain)
                        self.vcm.push_impulses([Impulse("impact", hi if not step else .06,
                                                       hi if step else .06, 54., 220.)])
                        delay = .275
                    else:
                        s = self.settings
                        off = adaptive_trigger.off()
                        tap_amp = min(8, max(5, round(7 * s.throttle_shift_gain)))
                        if step == 0:
                            impulses = []
                            if s.shift_cue_gain > 0 and s.throttle_shift_gain > 0:
                                amp = min(1.0, max(0.85, s.shift_cue_gain * s.throttle_shift_gain))
                                impulses.append(Impulse("shift_cue", amp, amp, 62.0, 155.0))
                            if s.enable_shift_speaker_beep and s.shift_speaker_volume > 0.01:
                                vol = min(1.0, max(0.0, s.shift_speaker_volume))
                                impulses.append(Impulse("speaker_beep", vol, vol, 1568.0, 86.0))
                            if impulses:
                                self.vcm.push_impulses(impulses)
                            if s.r2_shift_tap and s.throttle_shift_gain > 0.01:
                                self.hid.set_triggers(off, adaptive_trigger.rigid_zones([tap_amp] * 10))
                            delay = 0.055
                        elif step == 1:
                            if s.r2_shift_tap:
                                self.hid.set_triggers(off, off)
                            delay = 0.045
                        elif step == 2:
                            if s.r2_shift_tap and s.throttle_shift_gain > 0.01:
                                self.hid.set_triggers(off, adaptive_trigger.rigid_zones([tap_amp] * 10))
                            delay = 0.065
                        else:
                            if s.r2_shift_tap:
                                self.hid.set_triggers(off, off)
                            delay = 0.060
                if cancel.wait(delay):
                    return
        except Exception as exc:
            self._error(exc)
        finally:
            with self._lock:
                if self._test_cancel is cancel:
                    self._neutral()
