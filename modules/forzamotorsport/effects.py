"""Forza Motorsport-aware adaptive trigger logic.

  TriggerAnimations - every effect (ABS, rev limiter, wheelspin).
                      Owns timing state for effects that span frames.
  Controller        - builds L2 / R2 and produces a frame for each per tick.
"""
import time

from modules.dualsense.adaptive_trigger import (
    RAW_MAX, off, rigid, vibrate, vibrate_zones, rigid_zones,
)

# Below this car speed (km/h) we trust raw wheel rotation instead of slip_ratio
# (slip_ratio degenerates near zero speed). Above it, slip_ratio is canonical.
LOW_SPEED_KMH = 5.0
# Wheel angular speed (rad/s) above which we count as spinning at standstill.
# ~30 rad/s = ~3 wheel revs/sec, clearly spun-up regardless of tire size.
BURNOUT_ROT_THRESHOLD = 30.0

# Forza drive_train enum -> wheels that receive engine torque.
DRIVEN_WHEELS = {0: ("fl", "fr"), 1: ("rl", "rr"), 2: ("fl", "fr", "rl", "rr")}


def _amp_to_strength(amp_byte):
    return max(1, min(8, (max(0, int(amp_byte)) // 32) + 1))

def _max_slip(t, prefix, wheels=("fl", "fr", "rl", "rr")):
    return max(abs(t[f"{prefix}_{w}"]) for w in wheels)


# --- Animations -----------------------------------------------------------

class TriggerAnimations:
    """Every trigger effect lives here. Methods return an HID frame or None."""

    def __init__(self):
        self._rev_until = 0.0

    def rev_buzz(self, t, s, now):
        # Brief hold so rpm bouncing against the limit doesn't stutter.
        if not s.enable_rev_limiter:
            return None
        if t["accel"] >= s.accel_deadzone:
            max_rpm = t["max_rpm"]
            rpm_r = t["rpm"] / max_rpm if max_rpm > 0 else 0.0
            if rpm_r > s.rev_limit_ratio:
                self._rev_until = now + s.rev_limit_hold_ms / 1000.0
        if now < self._rev_until:
            return vibrate(s.rev_limit_freq, s.rev_limit_amp)
        return None

    def wheelspin_buzz(self, t, s, now):
        # R2 buzz when tires lose grip (wheelspin or drift).
        # At speed: tire_combined_slip catches both longitudinal + lateral slip.
        # At standstill: slip values degenerate, so trust raw wheel rotation.
        if not s.enable_wheelspin_buzz:
            return None
        if t["accel"] < s.accel_deadzone:
            return None
        wheels = DRIVEN_WHEELS.get(t["drive_train"], ("fl", "fr", "rl", "rr"))
        # Use grip_limit_slip_threshold as the slip trigger point (seamless handoff)
        slip_trigger = s.grip_limit_slip_threshold
        if t["speed"] < LOW_SPEED_KMH:
            if max(abs(t[f"wheel_rotation_speed_{w}"]) for w in wheels) < BURNOUT_ROT_THRESHOLD:
                return None
        else:
            if max(abs(t[f"tire_combined_slip_{w}"]) for w in wheels) < slip_trigger:
                return None
        # Surface profile: tarmac amp is the reference, others scale off it.
        amp = s.wheelspin_amp
        if any(t[f"wheel_in_puddle_{w}"] > 0 for w in wheels):
            return vibrate(130, 1)            # water: tarmac freq, slippery -> half amp
        rumble = max(abs(t[f"surface_rumble_{w}"]) for w in wheels)
        if rumble > 0.30:                                    # gravel / rocks: chunky thump
            return vibrate(15, min(255, amp * 3))
        if rumble > 0.10:                                    # dirt / loose: low rumble
            return vibrate(45, min(255, int(amp * 2)))
        return vibrate(130, amp)                             # tarmac: sharp squeal

    def grip_limit_warning(self, t, s, now):
        # R2 progressive buzz as tires approach grip limit.
        # tire_combined_slip: 0 = full grip, threshold = limit, >threshold = slipping.
        # Vibration ramps up as slip approaches threshold, max AT threshold.
        # Beyond threshold, wheelspin_buzz takes over.
        if not s.enable_grip_limit_warning:
            return None
        if t["accel"] < s.accel_deadzone:
            return None
        if t["speed"] < s.grip_limit_min_speed_kmh:
            return None
        wheels = DRIVEN_WHEELS.get(t["drive_train"], ("fl", "fr", "rl", "rr"))
        max_slip = max(abs(t[f"tire_combined_slip_{w}"]) for w in wheels)
        threshold = s.grip_limit_slip_threshold
        # Only warn below threshold; at/above threshold let wheelspin_buzz handle it
        if max_slip < threshold * 0.3 or max_slip >= threshold:
            return None
        # Progressive: 0 at 30% of threshold, 1.0 at threshold
        progress = (max_slip - threshold * 0.3) / (threshold * 0.7)
        amp = max(1, min(255, int(s.grip_limit_amp * progress)))
        return vibrate(s.grip_limit_freq, amp)

    def abs_pulse(self, t, s):
        if not s.enable_abs:
            return None
        if t["brake"] < s.abs_brake_threshold or t["speed"] < s.abs_min_speed_kmh:
            return None
        if (_max_slip(t, "tire_slip_ratio") < s.abs_slip_ratio_threshold
                and _max_slip(t, "tire_combined_slip") < s.abs_combined_slip_threshold):
            return None
        return vibrate(s.abs_freq, s.abs_amp)


# --- Controller -----------------------------------------------------------

class Controller:
    """Produces (L2, R2) frames per tick.

    Each chain returns the FIRST non-empty effect; later items are masked.

    L2 priority (top wins):
        1. ABS pulse           - tire lockup buzz under hard braking
        2. Static brake wall   - optional fixed wall at brake_static_wall_at

    R2 priority (top wins):
        1. Rev limiter buzz    - rpm/max_rpm >= rev_limit_ratio
        2. Grip limit warning  - tires approaching slip threshold (pre-warning)
        3. Wheelspin buzz      - driven wheels slipping (surface-aware)
    """

    def __init__(self, settings):
        self.anim = TriggerAnimations()

    def update(self, t, s):
        if not t["on"]:
            return off(), off()
        now = time.monotonic()
        return self.L2(t, s, now), self.R2(t, s, now)

    def L2(self, t, s, now):
        # 1. ABS pulse - tire lockup under hard braking
        pulse = self.anim.abs_pulse(t, s)
        if pulse:
            return pulse

        # 2. Static brake wall - optional fixed wall mid-travel
        if s.enable_brake_static_wall:
            n = max(1, min(9, 2))
            strength = _amp_to_strength(s.brake_static_wall_force)
            start = min(9, int(s.brake_static_wall_at) * 10 // 256)
            zones = [strength if i >= start else 0 for i in range(10)]
            return rigid_zones(zones)

        return off()

    def R2(self, t, s, now):
        # 1. Rev limiter buzz - rpm at/over rev_limit_ratio
        rev = self.anim.rev_buzz(t, s, now)
        if rev:
            return rev

        # 2. Grip limit warning - tires approaching slip threshold (pre-warning)
        grip = self.anim.grip_limit_warning(t, s, now)
        if grip is not None:
            return grip

        # 3. Wheelspin buzz - driven wheels spinning, surface-aware amp/freq
        spin = self.anim.wheelspin_buzz(t, s, now)
        if spin is not None:
            return spin

        return off()
