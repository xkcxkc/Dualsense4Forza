"""将同侧前后轮的路感分别映射到左右握把。"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from modules.config.settings import Settings
from modules.telemetry.packet import TelemetryFrame
from .shift_advisor import ShiftCueEvent
from .trigger_mapper import _oversteer


@dataclass(slots=True)
class Impulse:
    kind: str
    left: float
    right: float
    freq_hz: float
    duration_ms: float


@dataclass(slots=True)
class HapticState:
    macro_left: float = 0.0
    macro_right: float = 0.0
    macro_freq_left: float = 55.0
    macro_freq_right: float = 55.0
    micro_left: float = 0.0
    micro_right: float = 0.0
    micro_freq_left: float = 190.0
    micro_freq_right: float = 190.0
    micro_grit_left: float = 0.0
    micro_grit_right: float = 0.0
    engine_level: float = 0.0
    engine_freq: float = 70.0
    impulses: list[Impulse] = field(default_factory=list)
    front_lock_l: float = 0.0
    front_lock_r: float = 0.0
    rear_slip_l: float = 0.0
    rear_slip_r: float = 0.0
    oversteer_index: float = 0.0
    curb_l: float = 0.0
    curb_r: float = 0.0


def _unit(x):
    return min(1.0, max(0.0, x))


def _ramp(x, lo, hi):
    t = _unit((x - lo) / max(hi - lo, 1e-6))
    return t * t * (3 - 2 * t)


class HapticsMapper:
    def __init__(self):
        self.reset()

    def reset(self):
        self.prev_susp = None
        self.prev_accel = None
        self.prev_gear = 0
        self.curb_phase = 0.0

    def _impacts(self, f: TelemetryFrame, s: Settings, out: HapticState):
        susp = (f.norm_suspension_travel_fl, f.norm_suspension_travel_fr,
                f.norm_suspension_travel_rl, f.norm_suspension_travel_rr)
        accel = (f.accel_x, f.accel_y, f.accel_z)
        gain = s.vcm_suspension_gain * s.macro_gain
        if self.prev_susp is not None:
            deltas = [abs(a - b) for a, b in zip(susp, self.prev_susp)]
            bumps = [_unit((d - 0.025) / 0.105) if d <= 0.65 else 0.0 for d in deltas]
            peak = max(bumps)
            if peak:
                left = _unit(max(bumps[::2]) * gain)
                right = _unit(max(bumps[1::2]) * gain)
                out.impulses.append(Impulse("impact", left, right, 62 - 17 * peak, 45 + 20 * peak))
        if self.prev_accel is not None:
            jump = math.dist(accel, self.prev_accel)
            if jump > 18:
                amp = _unit((jump - 18) / 30 * gain)
                out.impulses.append(Impulse("impact", amp, amp, 42.0, 70.0))
        # 忽略 FM8 换挡过渡帧（Gear=11）与空挡，避免单次换挡重复触发顿挫。
        engaged_gear = f.gear if 1 <= f.gear <= 10 else self.prev_gear
        if 1 <= f.gear <= 10 and self.prev_gear >= 1 and self.prev_gear != f.gear:
            amp = _unit(s.vcm_shift_thump_gain * s.macro_gain)
            out.impulses.append(Impulse("shift_thump", amp, amp, 58.0, 42.0))
        self.prev_susp, self.prev_accel, self.prev_gear = susp, accel, engaged_gear

    def update(self, frame: TelemetryFrame, s: Settings, dt_s: float,
               shift_cue: ShiftCueEvent | None = None) -> HapticState:
        f = frame
        out = HapticState()
        if not f.is_race_on:
            self.reset()
            return out
        self._impacts(f, s, out)
        speed = _ramp(f.speed_kmh, 0, 200)
        out.curb_l = _unit(max(f.wheel_on_rumble_strip_fl, f.wheel_on_rumble_strip_rl))
        out.curb_r = _unit(max(f.wheel_on_rumble_strip_fr, f.wheel_on_rumble_strip_rr))
        out.macro_freq_left = out.macro_freq_right = 40 + 36 * speed
        self.curb_phase = (self.curb_phase + max(0, dt_s) * (5 + 16 * speed)) % 1
        pulse = 0.73 + 0.27 * math.sin(math.tau * self.curb_phase)
        curb = pulse * s.vcm_curb_gain * s.macro_gain
        out.macro_left = _unit(out.curb_l * curb)
        out.macro_right = _unit(out.curb_r * curb)

        if f.speed_kmh > 15:
            if f.brake > 15:
                lo, hi = s.l2_prelock_start * 0.85, s.l2_lock_start * 1.35
                out.front_lock_l = _ramp(abs(f.tire_slip_ratio_fl), lo, hi)
                out.front_lock_r = _ramp(abs(f.tire_slip_ratio_fr), lo, hi)
            excess = _oversteer(f)
            if f.accel > 40 or excess > 0.35:
                out.oversteer_index = _unit(excess)
                front = max(f.tire_combined_slip_fl, f.tire_combined_slip_fr)

                def rear(ratio, angle, combined):
                    spin = _ramp(abs(ratio), s.r2_slip_start * 0.8, s.r2_slip_start + 0.8)
                    lateral = _ramp(abs(angle), s.r2_oversteer_start * 0.8, 1.6)
                    return max(spin, lateral * _ramp(combined - front * 1.15, 0.15, 0.8))

                out.rear_slip_l = rear(f.tire_slip_ratio_rl, f.tire_slip_angle_rl, f.tire_combined_slip_rl)
                out.rear_slip_r = rear(f.tire_slip_ratio_rr, f.tire_slip_angle_rr, f.tire_combined_slip_rr)

        def micro(surface, lock, slip):
            road = _ramp(surface, 0, 3.8) * _ramp(f.speed_kmh, 5, 20)
            texture = 0.75 * road * s.vcm_surface_gain
            brake = lock * s.vcm_tire_scrub_gain * (1.25 if s.l2_mode == "pure_vcm" else 1)
            rear_level = slip * s.vcm_tire_scrub_gain
            total = texture + brake + rear_level
            if total <= 0:
                return 0.0, 190.0, 0.0
            # 以各来源振幅加权，轮胎打滑时仍保留路面纹理。
            freq = (texture * (145 + 50 * speed) + brake * (175 + 65 * lock)
                    + rear_level * (210 + 70 * slip)) / total
            return _unit(total * s.micro_gain), freq, 0.5 + 0.4 * road

        out.micro_left, out.micro_freq_left, out.micro_grit_left = micro(
            max(f.surface_rumble_fl, f.surface_rumble_rl), out.front_lock_l, out.rear_slip_l)
        out.micro_right, out.micro_freq_right, out.micro_grit_right = micro(
            max(f.surface_rumble_fr, f.surface_rumble_rr), out.front_lock_r, out.rear_slip_r)
        rpm = _unit(f.rpm / f.max_rpm) if f.max_rpm > 0 else 0.0
        out.engine_level = _unit(rpm * s.vcm_engine_gain * s.micro_gain)
        out.engine_freq = 55 + 60 * rpm
        if shift_cue and shift_cue.triggered:
            if s.shift_cue_gain > 0 and s.throttle_shift_gain > 0:
                amp = _unit(max(0.65, s.shift_cue_gain * s.throttle_shift_gain))
                out.impulses.append(Impulse("shift_cue", amp, amp, 125.0, 114.0))
            if s.enable_shift_speaker_beep and s.shift_speaker_volume > 0.01:
                vol = _unit(s.shift_speaker_volume)
                out.impulses.append(Impulse("speaker_beep", vol, vol, 1568.0, 86.0))
        return out
