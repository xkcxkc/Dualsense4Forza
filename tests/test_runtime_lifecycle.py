"""使用内存中的手柄和监听器验证引擎生命周期。"""
import csv
import json
import shutil
from queue import Empty, Queue
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

import pytest

from modules.config import paths, preferences
from modules.config.settings import Settings
from modules.dualsense import adaptive_trigger
from modules.dualsense.hid_transport import DualSenseHID, TRIG_FLAGS, _BT, _USB
from modules.engine import RuntimeEngine
from modules.telemetry import CSV_COLUMNS, TelemetryFrame, frame_to_csv_row


class Listener:
    def __init__(self):
        self.frames = Queue()

    def recv_frame(self):
        try:
            return self.frames.get(timeout=.02), None
        except Empty:
            return None, None

    def close(self):
        pass


def wait_for(predicate, timeout=3):
    end = monotonic() + timeout
    while not predicate():
        assert monotonic() < end, "等待引擎状态超时"
        sleep(.01)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CAR_DYNO_CACHE", tmp_path / "dyno.json")
    settings = Settings(recordings_dir=str(tmp_path / "records"), record_min_seconds=0)
    hid = Mock(connected=True, transport="USB", dev_serial="test")
    audio = Mock(running=True, mode="VCM", device_label="test")
    watcher = Mock()
    watcher.is_game_running.return_value = False
    listener = Listener()
    engine = RuntimeEngine(settings, hid, audio, watcher, lambda: listener)
    try:
        yield engine, hid, audio, watcher, listener
    finally:
        engine.stop()


def race(i=0):
    return TelemetryFrame(is_race_on=True, car_ordinal=123, car_performance_index=777,
                          timestamp_ms=1000 + i * 17, speed_ms=30., gear=3, rpm=4000 + i * 30,
                          max_rpm=8000., power=150000., accel=255)


def test_manual_standby(runtime):
    engine, hid, audio, watcher, listener = runtime
    assert not engine.get_snapshot().armed
    watcher.is_game_running.return_value = True
    engine.start()
    wait_for(lambda: engine.get_snapshot().armed)
    listener.frames.put(race())
    wait_for(lambda: audio.update_state.called)
    hid.reset_neutral.reset_mock()
    audio.silence.reset_mock()
    assert not engine.toggle_armed()
    hid.reset_neutral.assert_called_once()
    audio.silence.assert_called_once()
    listener.frames.put(race(1))
    wait_for(lambda: len(engine.get_snapshot().trace) == 2)
    wait_for(lambda: watcher.is_game_running.call_count >= 2)
    assert not engine.get_snapshot().armed
    assert engine.get_dyno_snapshot().samples == 2
    assert engine.get_snapshot().record_rows == 2
    assert engine.toggle_armed()


def test_offline_replay(runtime, tmp_path):
    engine, hid, audio, _, _ = runtime
    path = tmp_path / "race.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(CSV_COLUMNS)
        for i in range(36):
            frame = race(i)
            if i >= 20:
                frame.accel, frame.brake = 0, 180
                frame.tire_slip_ratio_fl = .92 if i == 20 else .83
            writer.writerow(frame_to_csv_row(frame))
    assert engine.start_replay(path) == 36
    engine.set_armed(True)
    engine.start()
    wait_for(lambda: len(engine.get_snapshot().trace) == 36)
    wait_for(lambda: not engine.get_snapshot().replay_active)
    assert engine.get_dyno_snapshot(123, 777).samples == 20
    assert engine.get_snapshot().dyno.samples == 20
    assert audio.update_state.call_count == 36
    assert [call.args[0] for call in hid.set_triggers.call_args_list] == [
        adaptive_trigger.off(), adaptive_trigger.vibrate_zones(1, 58, 2, 0)]
    snap = engine.get_snapshot()
    assert not snap.recording and not snap.record_rows and not snap.receiving_udp
    assert not list(engine.recordings_dir().glob("*.csv"))
    assert not snap.last_error


def test_idle_timeout(runtime):
    engine, hid, audio, _, listener = runtime
    engine.start()
    listener.frames.put(race())
    wait_for(lambda: hid.set_triggers.called)
    before = hid.reset_neutral.call_count
    wait_for(lambda: hid.reset_neutral.call_count > before)
    assert audio.silence.call_count >= 2
    assert not engine.get_snapshot().receiving_udp
    assert engine.get_snapshot().running
    listener.frames.put(race(1))
    wait_for(lambda: hid.set_triggers.call_count == 2)


def test_slow_audio_start_does_not_block_udp(runtime):
    engine, hid, audio, _, listener = runtime
    ready = Event()
    audio.running = False

    def slow_start():
        ready.wait(3)
        audio.running = True

    audio.start.side_effect = slow_start
    engine.start()
    try:
        wait_for(lambda: audio.start.called)
        listener.frames.put(race())
        wait_for(lambda: hid.set_hid_rumble.called, timeout=1)
        assert engine.get_snapshot().hid_rumble_fallback
    finally:
        ready.set()
    wait_for(lambda: audio.running)
    listener.frames.put(race(1))
    wait_for(lambda: audio.update_state.called)
    hid.set_audio_haptics_mode.assert_called_once_with(True, speaker_enabled=False)
    audio.start.assert_called_once()


def test_desk_trigger_returns_to_off(runtime):
    engine, hid, _, _, _ = runtime
    engine.start()
    engine.test_effect("l2_micro")
    wait_for(lambda: hid.set_triggers.call_count == 2)
    off = adaptive_trigger.off()
    assert hid.set_triggers.call_args_list[0].args == (
        adaptive_trigger.vibrate_zones(1, 58, 2, 0), off)
    assert hid.set_triggers.call_args.args == (off, off)


def test_migrate_preferences(tmp_path):
    path = tmp_path / "preferences.json"
    if paths.PREFS_PATH.exists():
        shutil.copyfile(paths.PREFS_PATH, path)
    raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    # 已升级的本地配置或全新检出也要覆盖旧版危险参数。
    if not raw or raw.get("schema_version") == 2:
        raw = {"globals": {"udp_port": 5555, "language": "en", "enable_reconnect": False},
               "profiles": {"Default": {"enable_abs": False, "abs_freq": 255}}}
        path.write_text(json.dumps(raw), encoding="utf-8")
    settings = Settings()
    preferences.load(settings, path)
    migrated = json.loads(path.read_text(encoding="utf-8"))
    assert migrated["schema_version"] == 2
    assert settings.udp_port == raw["globals"]["udp_port"]
    assert settings.language == raw["globals"]["language"]
    assert settings.enable_reconnect
    assert settings.l2_freq_prelock == 58 and settings.l2_freq_lock == 42
    assert not {"enable_abs", "abs_freq"} & migrated["profiles"]["Default"].keys()


def test_hid_usb_trigger_report_keeps_audio_haptics_bits_clear():
    left = adaptive_trigger.vibrate_zones(2, 46, 1, 0)
    right = adaptive_trigger.off()

    def run_case(lay, audio):
        hid = DualSenseHID(enable_reconnect=False)
        dev = Mock()
        dev.write.return_value = lay["size"]
        dev.read.side_effect = [b"\x01", b""]
        hid.dev = dev
        hid.lay = lay
        hid._audio = audio
        hid._last_input_at = monotonic()
        hid.set_triggers(left, right)
        hid._exchange()
        assert dev.write.call_count == 1
        return dev.write.call_args.args[0]

    usb_audio = run_case(_USB, True)
    assert usb_audio[0] == 0x02
    assert usb_audio[1] == TRIG_FLAGS
    assert (usb_audio[1] & 0x03) == 0
    assert usb_audio[3:5] == b"\x00\x00"

    usb_no_audio = run_case(_USB, False)
    assert usb_no_audio[0] == 0x02
    assert usb_no_audio[1] == TRIG_FLAGS
    assert (usb_no_audio[1] & 0x03) == 0

    bt = run_case(_BT, False)
    assert bt[0] == 0x31
    assert bt[2] == TRIG_FLAGS
    assert (bt[2] & 0x03) == 0


def test_hid_mode_flags_for_audio_haptics_and_rumble():
    def run_mode(setup_fn):
        hid = DualSenseHID(enable_reconnect=False)
        dev = Mock()
        dev.write.return_value = _USB["size"]
        dev.read.side_effect = [b"\x01", b""]
        hid.dev = dev
        hid.lay = _USB
        hid._last_input_at = monotonic()
        setup_fn(hid)
        hid._exchange()
        return [call.args[0] for call in dev.write.call_args_list]

    writes = run_mode(lambda h: h.set_audio_haptics_mode(True, speaker_enabled=False))
    assert len(writes) == 1
    assert writes[0][0] == 0x02
    assert writes[0][1] == 0x00
    assert (writes[0][1] & 0x03) == 0
    assert writes[0][3:5] == b"\x00\x00"

    writes = run_mode(lambda h: h.set_audio_haptics_mode(True, speaker_enabled=True))
    assert len(writes) == 1
    assert writes[0][0] == 0x02
    assert writes[0][1] == (0x20 | 0x80)
    assert (writes[0][1] & 0x03) == 0
    assert writes[0][3:5] == b"\x00\x00"

    writes = run_mode(lambda h: h.set_hid_rumble(0.5, 0.2))
    assert len(writes) == 1
    assert writes[0][0] == 0x02
    assert writes[0][1] == 0x03
    assert any(writes[0][3:5])

    writes = run_mode(lambda h: h.set_hid_rumble(0.0, 0.0))
    assert len(writes) == 1
    assert writes[0][0] == 0x02
    assert writes[0][1] == 0x00
    assert writes[0][3:5] == b"\x00\x00"

    writes = run_mode(lambda h: h.reset_neutral())
    assert writes[0][0] == 0x02
    assert writes[0][1] == 0x00
    assert writes[0][3:5] == b"\x00\x00"


def test_vcm_mode_fast_reassert_on_pedal_edge(runtime):
    engine, hid, audio, _, listener = runtime
    engine.start()
    listener.frames.put(race(0))
    wait_for(lambda: audio.update_state.called)
    hid.set_audio_haptics_mode.reset_mock()

    started = monotonic()
    for step in range(1, 6):
        f = race(step)
        f.accel = 0
        f.brake = 0
        listener.frames.put(f)
        sleep(0.05)

    wait_for(lambda: hid.set_audio_haptics_mode.called, timeout=0.5)
    assert monotonic() - started < 0.5
    hid.set_audio_haptics_mode.assert_any_call(True, force=True, speaker_enabled=False)
