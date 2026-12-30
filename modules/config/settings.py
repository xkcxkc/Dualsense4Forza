"""All tunables in one place. Forces 0-255, frequencies in Hz."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Settings:
    # MARK: UDP
    udp_host: str = "127.0.0.1"               # bind address for Forza Data Out
    udp_port: int = 5300                      # match Forza HUD setting
    udp_timeout: float = 0.5                  # socket recv timeout (s)
    packet_format: str = "dash"               # "sled" or "dash" - must match Forza Data Out Packet Format setting

    # MARK: Pedal shared
    pedal_value_max: int = 255                # raw pedal byte range. DO NOT CHANGE

    # MARK: Pedal dead zones
    accel_deadzone: int = 30                  # ignore throttle pedal below this byte
    brake_deadzone: int = 50                  # ignore brake pedal below this byte

    # MARK: L2 static wall (optional)
    enable_brake_static_wall: bool = False    # optional fixed wall mid-travel
    brake_static_wall_at: int = 128           # pedal byte where the static wall sits
    brake_static_wall_force: int = 255        # static wall strength

    # MARK: L2 ABS pulse
    # Vibrates when tire slip crosses thresholds under hard braking.
    enable_abs: bool = True
    abs_brake_threshold: int = 80             # min brake byte to arm
    abs_min_speed_kmh: float = 15.0           # min speed to arm
    abs_slip_ratio_threshold: float = 1.0     # per-wheel slip trigger
    abs_combined_slip_threshold: float = 1.0  # combined slip trigger
    abs_freq: int = 10                        # pulse frequency
    abs_amp: int = 20                         # pulse amplitude

    # MARK: R2 rev limiter
    # Vibrates when rpm/max_rpm exceeds the ratio; brief hold smooths rpm bounce.
    enable_rev_limiter: bool = True
    rev_limit_ratio: float = 0.93             # fraction of max_rpm to fire at
    rev_limit_freq: int = 30                  # distinct from gravel/dirt drift (15/45 Hz)
    rev_limit_amp: int = 12                   # stronger than any drift surface so the warning stands out
    rev_limit_hold_ms: float = 120.0          # min on-time per trigger

    # MARK: R2 wheelspin buzz
    # `wheelspin_amp` is the tarmac reference. Off-road / water amps scale off it
    # (water 0.5x, dirt 1.5x, gravel 2x). Surface freqs are fixed in code.
    enable_wheelspin_buzz: bool = True
    wheelspin_amp: int = 3

    # MARK: R2 grip limit warning
    # Progressive vibration as tire_combined_slip approaches this threshold.
    # 0 = full grip, threshold = grip limit. Beyond threshold = wheelspin_buzz.
    enable_grip_limit_warning: bool = True
    grip_limit_slip_threshold: float = 0.8    # combined slip value = grip limit
    grip_limit_freq: int = 80                 # higher freq = sharper feel
    grip_limit_amp: int = 10                  # base amplitude (progressive)
    grip_limit_min_speed_kmh: float = 20.0    # don't warn at parking speeds

    # MARK: System - startup pulse
    enable_startup_pulse: bool = True
    startup_pulse_force: int = 150            # one-shot force test on connect

    # MARK: System - reconnect
    # Off by default for HidHide compatibility. On = USB unplug/replug recovers without restart.
    enable_reconnect: bool = False
    reconnect_interval_s: float = 5.0         # retry cadence when disconnected

    # MARK: System - controller selection
    # Lock to a specific DualSense by serial. Empty = auto (first found).
    # Soft lock: falls back to first-found if the locked one is missing.
    # USB and BT report different serials for the same controller.
    controller_lock_serial: str = ""

    # MARK: System - updates
    check_for_updates: bool = False           # ZUV loader checks GitHub for a new release at launch

    # MARK: System - language
    # Module name in `lang/` (en, zh). Unknown codes fall back to English.
    language: str = "zh"

    # MARK: System - auto exit
    # Closes when the game process disappears; telemetry-lost is a fallback for Task Manager kills.
    exit_on_game_close: bool = True
    game_process_name_contains: tuple = ("forzamotorsport",)   # substring match, case-insensitive
    game_poll_interval_s: float = 2.0                # psutil scan cadence
    telemetry_lost_exit_s: float = 60.0              # quit if no packets for this long after first packet
