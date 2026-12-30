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


def _cap(x: float, hi: float = 1.5) -> float:
    return min(hi, max(0.0, x))


def _ramp(x, lo, hi):
    t = _unit((x - lo) / max(hi - lo, 1e-6))
    return t * t * (3 - 2 * t)


def _curb_profile(curb: float, surface: float, speed: float, phase: float) -> tuple[float, float]:
    """按 FM8 路肩材质分层（平涂轻震 -> 中等 -> 锯齿重震 -> 香肠路肩）。"""
    if curb <= 0.0:
        return 0.0, 46.0 + 34.0 * speed
    s_wave = math.sin(math.tau * phase)
    if surface <= 0.0:
        # 合成测试或未附带材质分级的路肩回退曲线
        scale, base_p, mod_p, freq = 0.88, 0.60, 0.40, 46.0 + 34.0 * speed
    elif surface <= 1.9:
        # 平涂路肩（FM8 surf=1.5）：连续、柔和、偏轻
        scale, base_p, mod_p, freq = 0.45, 0.86, 0.14, 56.0 + 26.0 * speed
    elif surface <= 3.0:
        # 中等路肩（FM8 surf=2.6）：明显棱纹起伏
        scale, base_p, mod_p, freq = 0.78, 0.64, 0.36, 48.0 + 32.0 * speed
    elif surface <= 4.5:
        # 锯齿路肩（FM8 surf=3.8）：强烈、深沉、颗粒分明
        scale, base_p, mod_p, freq = 1.08, 0.46, 0.54, 44.0 + 32.0 * speed
    else:
        # 香肠路肩 / 重度出界（FM8 surf=6.0）
        scale, base_p, mod_p, freq = 1.25, 0.44, 0.56, 42.0 + 30.0 * speed
    pulse = max(0.08, base_p + mod_p * s_wave)
    return curb * scale * pulse, freq


class HapticsMapper:
    def __init__(self):
        self.reset()

    def reset(self):
        self.prev_susp = None
        self.prev_accel = None
        self.prev_gear = 0
        self.curb_phase = 0.0
        self.road_env_l = 0.0
        self.road_env_r = 0.0

    def _impacts(self, f: TelemetryFrame, s: Settings, dt_s: float, out: HapticState):
        susp = (f.norm_suspension_travel_fl, f.norm_suspension_travel_fr,
                f.norm_suspension_travel_rl, f.norm_suspension_travel_rr)
        accel = (f.accel_x, f.accel_y, f.accel_z)
        gain = s.vcm_suspension_gain * s.macro_gain
        if self.prev_susp is not None:
            deltas = [abs(a - b) for a, b in zip(susp, self.prev_susp)]
            dl = max(deltas[0] if deltas[0] <= 0.65 else 0.0,
                     deltas[2] if deltas[2] <= 0.65 else 0.0)
            dr = max(deltas[1] if deltas[1] <= 0.65 else 0.0,
                     deltas[3] if deltas[3] <= 0.65 else 0.0)
            release = min(1.0, max(dt_s, 0.008) / 0.055)
            self.road_env_l += (0.65 if dl > self.road_env_l else release) * (dl - self.road_env_l)
            self.road_env_r += (0.65 if dr > self.road_env_r else release) * (dr - self.road_env_r)
            bumps = [_unit((d - 0.020) / 0.075) if d <= 0.65 else 0.0 for d in deltas]
            peak = max(bumps)
            if peak:
                left = _cap(max(bumps[::2]) * gain * 1.25, 1.4)
                right = _cap(max(bumps[1::2]) * gain * 1.25, 1.4)
                out.impulses.append(Impulse("impact", left, right, 64.0 - 18.0 * peak, 60.0 + 35.0 * peak))
        if self.prev_accel is not None:
            jump = math.dist(accel, self.prev_accel)
            if jump > 15.0:
                amp = _cap((jump - 15.0) / 24.0 * gain * 1.2, 1.4)
                out.impulses.append(Impulse("impact", amp, amp, 46.0, 85.0))
        # 忽略 FM8 换挡过渡帧（Gear=11）与空挡，避免单次换挡重复触发顿挫。
        engaged_gear = f.gear if 1 <= f.gear <= 10 else self.prev_gear
        if 1 <= f.gear <= 10 and self.prev_gear >= 1 and self.prev_gear != f.gear:
            amp = _cap(s.vcm_shift_thump_gain * s.macro_gain * 1.15, 1.4)
            out.impulses.append(Impulse("shift_thump", amp, amp, 58.0, 65.0))
        self.prev_susp, self.prev_accel, self.prev_gear = susp, accel, engaged_gear

    def update(self, frame: TelemetryFrame, s: Settings, dt_s: float,
               shift_cue: ShiftCueEvent | None = None) -> HapticState:
        f = frame
        out = HapticState()
        if not f.is_race_on:
            self.reset()
            return out
        self._impacts(f, s, dt_s, out)
        speed = _ramp(f.speed_kmh, 0.0, 200.0)
        spd_gate = _ramp(f.speed_kmh, 8.0, 35.0)
        out.curb_l = _unit(max(f.wheel_on_rumble_strip_fl, f.wheel_on_rumble_strip_rl))
        out.curb_r = _unit(max(f.wheel_on_rumble_strip_fr, f.wheel_on_rumble_strip_rr))
        surf_l = max(f.surface_rumble_fl, f.surface_rumble_rl)
        surf_r = max(f.surface_rumble_fr, f.surface_rumble_rr)
        self.curb_phase = (self.curb_phase + max(0.0, dt_s) * (7.0 + 18.0 * speed)) % 1.0
        curb_raw_l, out.macro_freq_left = _curb_profile(out.curb_l, surf_l, speed, self.curb_phase)
        curb_raw_r, out.macro_freq_right = _curb_profile(out.curb_r, surf_r, speed, self.curb_phase)
        curb_ml = curb_raw_l * s.vcm_curb_gain
        curb_mr = curb_raw_r * s.vcm_curb_gain
        road_macro_l = _ramp(self.road_env_l, 0.0025, 0.042) * 0.42 * s.vcm_suspension_gain * spd_gate
        road_macro_r = _ramp(self.road_env_r, 0.0025, 0.042) * 0.42 * s.vcm_suspension_gain * spd_gate
        raw_ml = max(curb_ml, road_macro_l) + 0.25 * min(curb_ml, road_macro_l)
        raw_mr = max(curb_mr, road_macro_r) + 0.25 * min(curb_mr, road_macro_r)
        out.macro_left = _cap(raw_ml * s.macro_gain, 1.5)
        out.macro_right = _cap(raw_mr * s.macro_gain, 1.5)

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

        if f.speed_kmh > 20.0 and abs(f.accel_x) > 3.5:
            lat = _ramp(abs(f.accel_x), 3.5, 16.5)
            slip_l = max(abs(f.tire_slip_angle_fl), abs(f.tire_slip_angle_rl))
            slip_r = max(abs(f.tire_slip_angle_fr), abs(f.tire_slip_angle_rr))
            # FM8 实测约定：左转 accel_x < 0 -> 右外侧胎受力；右转 accel_x > 0 -> 左外侧胎受力
            w_l, w_r = (1.0, 0.25) if f.accel_x > 0 else (0.25, 1.0)
            corner_l = lat * w_l * (0.45 + 0.55 * _ramp(slip_l, 0.15, 1.35)) * 0.42 * s.vcm_tire_scrub_gain
            corner_r = lat * w_r * (0.45 + 0.55 * _ramp(slip_r, 0.15, 1.35)) * 0.42 * s.vcm_tire_scrub_gain
        else:
            corner_l = corner_r = 0.0

        road_micro_l = _ramp(self.road_env_l, 0.0018, 0.028) * 0.46 * s.vcm_surface_gain * spd_gate
        road_micro_r = _ramp(self.road_env_r, 0.0018, 0.028) * 0.46 * s.vcm_surface_gain * spd_gate

        def micro(surface, road_micro, corner, lock, slip):
            spd_s = _ramp(f.speed_kmh, 5.0, 20.0)
            if surface >= 0.4:
                road = (0.35 + 0.65 * _unit((surface - 0.4) / 3.4)) * spd_s
            else:
                road = _ramp(surface, 0.0, 0.4) * 0.35 * spd_s
            texture = 1.05 * road * s.vcm_surface_gain
            tex_freq = (138.0 + 42.0 * speed) if surface < 2.2 else (152.0 + 55.0 * speed)
            brake = lock * s.vcm_tire_scrub_gain * (1.35 if s.l2_mode == "pure_vcm" else 1.10)
            rear_level = slip * s.vcm_tire_scrub_gain * 1.10
            total = texture + road_micro + corner + brake + rear_level
            if total <= 0:
                return 0.0, 190.0, 0.0
            # 以各来源振幅加权，轮胎打滑时仍保留路面纹理。
            freq = (
                texture * tex_freq
                + road_micro * (155.0 + 65.0 * speed)
                + corner * (165.0 + 70.0 * _unit(corner / 0.45))
                + brake * (180.0 + 65.0 * lock)
                + rear_level * (210.0 + 70.0 * slip)
            ) / total
            grit = _unit(0.55 + 0.45 * _unit(road + road_micro + corner + 0.5 * (lock + slip)))
            return _cap(total * s.micro_gain, 1.5), freq, grit

        out.micro_left, out.micro_freq_left, out.micro_grit_left = micro(
            surf_l, road_micro_l, corner_l,
            out.front_lock_l, out.rear_slip_l)
        out.micro_right, out.micro_freq_right, out.micro_grit_right = micro(
            surf_r, road_micro_r, corner_r,
            out.front_lock_r, out.rear_slip_r)
        rpm = _unit(f.rpm / f.max_rpm) if f.max_rpm > 0 else 0.0
        throttle = _unit(f.accel / 255.0)
        engine_base = min(0.48, max(0.0, s.vcm_engine_gain) * 2.5)
        out.engine_level = _cap(rpm * (0.40 + 0.60 * throttle) * engine_base * s.micro_gain, 0.9)
        out.engine_freq = 48.0 + 72.0 * rpm
        if shift_cue and shift_cue.triggered:
            if s.shift_cue_gain > 0 and s.throttle_shift_gain > 0:
                amp = _unit(max(0.85, s.shift_cue_gain * s.throttle_shift_gain))
                out.impulses.append(Impulse("shift_cue", amp, amp, 62.0, 155.0))
            if s.enable_shift_speaker_beep and s.shift_speaker_volume > 0.01:
                vol = _unit(s.shift_speaker_volume)
                out.impulses.append(Impulse("speaker_beep", vol, vol, 1568.0, 86.0))
        return out
