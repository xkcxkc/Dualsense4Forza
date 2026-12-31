"""将轮胎滑移与换挡提示编码为 DualSense 分区扳机帧。"""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

from modules.config.settings import Settings
from modules.telemetry.packet import TelemetryFrame
from .shift_advisor import ShiftCueEvent, _driven_slip

M_OFF, M_RIGID_ZONES, M_VIBRATE_ZONES = 0x05, 0x21, 0x26
Frame = tuple[int, tuple[int, ...]]
_OFF: Frame = (M_OFF, ())


@dataclass(slots=True)
class TriggerOutput:
    l2_frame: Frame
    r2_frame: Frame
    l2_label: str
    r2_label: str
    l2_intensity: float
    r2_intensity: float


def _zones(amp: int, freq: int = 0, start: int = 0) -> Frame:
    # 掩码区分未激活和强度 1，末端分区与其余分区等强。
    active = (1 << 10) - (1 << start)
    packed = sum((amp - 1) << (3 * i) for i in range(start, 10))
    data = active.to_bytes(2, "little") + packed.to_bytes(4, "little")
    return (M_VIBRATE_ZONES if freq else M_RIGID_ZONES,
            (*data, 0, 0, freq, 0))


class TriggerMapper:
    def __init__(self):
        self.reset()

    def reset(self):
        self._stage = 0
        self._tap_start = float("-inf")

    def _brake(self, f: TelemetryFrame, s: Settings) -> tuple[Frame, str, float]:
        if s.l2_mode == "pure_vcm":
            self._stage = 0
            return _OFF, "PURE_VCM", 0.0

        if f.brake >= 20 and f.speed_kmh >= 15:
            slip = max(abs(f.tire_slip_ratio_fl), abs(f.tire_slip_ratio_fr))
            # 仅在退出时降低阈值，避免临界点来回切换。
            lock = s.l2_lock_start - (0.06 if self._stage == 2 else 0)
            pre = s.l2_prelock_start - (0.04 if self._stage else 0)
            self._stage = 2 if slip >= lock else 1 if slip >= pre else 0
        else:
            self._stage = 0

        if not self._stage or s.brake_feedback_gain <= 0.01 or s.l2_max_amp < 1:
            base = min(2, int(s.l2_base_resistance))
            if base > 0:
                return _zones(base), "BASE", base / 8
            return _OFF, "OFF", 0.0

        locked = self._stage == 2
        if s.l2_mode == "pulse_abs":
            low, high, cap = (18, 28, 5) if locked else (26, 34, 3)
            floor = 2 if locked else 1
        else:
            low, high, cap = (36, 60, 2) if locked else (40, 68, 1)
            floor = 1
        freq = s.l2_freq_lock if locked else s.l2_freq_prelock
        freq = max(low, min(high, int(freq)))
        cap = min(cap, int(s.l2_max_amp))
        amp = min(cap, max(floor, round(cap * s.brake_feedback_gain)))
        start = 0 if locked else (1 if s.l2_mode == "pulse_abs" else 2)
        return _zones(amp, freq, start), "LOCKUP" if locked else "PRELOCK", amp / 8

    def _throttle(self, f: TelemetryFrame, s: Settings, now: float,
                  cue: ShiftCueEvent | None) -> tuple[Frame, str, float]:
        if not s.r2_shift_tap:
            self._tap_start = float("-inf")
        elif cue and cue.triggered:
            self._tap_start = now
        elapsed = now - self._tap_start
        if 0.0 <= elapsed < 0.165 and s.throttle_shift_gain > 0.01:
            if elapsed < 0.055 or elapsed >= 0.100:
                # 机械阻尼反推双击，全油门压到底也能清晰顶到食指，且绝不碰左刹车。
                strength = min(8, max(5, round(7 * s.throttle_shift_gain)))
                return _zones(strength, 0, 0), "SHIFT_KICK", strength / 8
            return _OFF, "SHIFT_GAP", 0.0

        if s.enable_r2_traction and f.speed_kmh >= 15 and f.accel >= 20 and s.r2_max_amp >= 1:
            sr = _driven_slip(f) if f.accel >= 30 else 0.0
            excess = _oversteer(f)
            angle = max(abs(f.tire_slip_angle_rl), abs(f.tire_slip_angle_rr))
            if sr >= s.r2_slip_start + 0.40 or excess > 0.55:
                amp = min(3, int(s.r2_max_amp))
                return _zones(amp, 32), "OVERSTEER" if excess > 0.55 else "WHEELSPIN", amp / 8
            if sr >= s.r2_slip_start or (angle >= s.r2_oversteer_start and excess > 0.15):
                return _zones(1, 44), "TRACTION_WARN", 1 / 8
        return _OFF, "OFF", 0.0

    def update(self, frame: TelemetryFrame, s: Settings, now_s: float | None = None,
               shift_cue: ShiftCueEvent | None = None) -> TriggerOutput:
        if not frame.is_race_on:
            self.reset()
            return TriggerOutput(_OFF, _OFF, "IDLE", "IDLE", 0.0, 0.0)
        left, ll, li = self._brake(frame, s)
        right, rl, ri = self._throttle(frame, s, monotonic() if now_s is None else now_s, shift_cue)
        return TriggerOutput(left, right, ll, rl, li, ri)


def _oversteer(f: TelemetryFrame) -> float:
    front = max(f.tire_combined_slip_fl, f.tire_combined_slip_fr)
    rear = max(f.tire_combined_slip_rl, f.tire_combined_slip_rr)
    return max(0.0, rear - 1.15 * front)
