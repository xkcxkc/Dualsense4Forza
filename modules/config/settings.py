"""Settings model, presets, and shared field metadata for v2."""

from __future__ import annotations

from dataclasses import dataclass, field

VALID_L2_MODES = ("micro_hf_anti_bounce", "pure_vcm", "pulse_abs")

PRESETS: dict[str, dict[str, object]] = {
    "abs_tc_off_pro": {
        "macro_gain": 1.0,
        "micro_gain": 1.0,
        "brake_feedback_gain": 0.85,
        "throttle_shift_gain": 0.85,
        "l2_mode": "micro_hf_anti_bounce",
        "l2_base_resistance": 0,
        "l2_max_amp": 1,
        "l2_prelock_start": 0.85,
        "l2_lock_start": 1.12,
        "l2_freq_prelock": 58,
        "l2_freq_lock": 42,
        "enable_r2_traction": True,
        "r2_max_amp": 2,
        "r2_slip_start": 0.60,
        "r2_oversteer_start": 0.72,
        "r2_shift_tap": True,
        "vcm_curb_gain": 1.0,
        "vcm_suspension_gain": 1.0,
        "vcm_shift_thump_gain": 0.9,
        "vcm_surface_gain": 0.8,
        "vcm_tire_scrub_gain": 1.0,
        "vcm_engine_gain": 0.08,
        "enable_shift_cue": True,
        "shift_cue_gain": 1.0,
        "enable_shift_speaker_beep": False,
        "shift_speaker_volume": 0.40,
    },
    "pure_vcm_zero_bounce": {
        "macro_gain": 1.0,
        "micro_gain": 1.2,
        "brake_feedback_gain": 0.0,
        "throttle_shift_gain": 0.85,
        "l2_mode": "pure_vcm",
        "l2_base_resistance": 0,
        "l2_max_amp": 1,
        "l2_prelock_start": 0.68,
        "l2_lock_start": 1.10,
        "l2_freq_prelock": 46,
        "l2_freq_lock": 36,
        "enable_r2_traction": True,
        "r2_max_amp": 1,
        "r2_slip_start": 0.60,
        "r2_oversteer_start": 0.72,
        "r2_shift_tap": False,
        "vcm_curb_gain": 1.0,
        "vcm_suspension_gain": 1.0,
        "vcm_shift_thump_gain": 0.9,
        "vcm_surface_gain": 0.8,
        "vcm_tire_scrub_gain": 1.25,
        "vcm_engine_gain": 0.08,
        "enable_shift_cue": True,
        "shift_cue_gain": 1.0,
        "enable_shift_speaker_beep": False,
        "shift_speaker_volume": 0.40,
    },
    "immersion": {
        "macro_gain": 1.35,
        "micro_gain": 1.25,
        "brake_feedback_gain": 1.0,
        "throttle_shift_gain": 1.05,
        "l2_mode": "micro_hf_anti_bounce",
        "l2_base_resistance": 1,
        "l2_max_amp": 3,
        "l2_prelock_start": 0.68,
        "l2_lock_start": 1.10,
        "l2_freq_prelock": 46,
        "l2_freq_lock": 36,
        "enable_r2_traction": True,
        "r2_max_amp": 3,
        "r2_slip_start": 0.60,
        "r2_oversteer_start": 0.72,
        "r2_shift_tap": True,
        "vcm_curb_gain": 1.25,
        "vcm_suspension_gain": 1.2,
        "vcm_shift_thump_gain": 1.2,
        "vcm_surface_gain": 1.1,
        "vcm_tire_scrub_gain": 1.1,
        "vcm_engine_gain": 0.22,
        "enable_shift_cue": True,
        "shift_cue_gain": 1.1,
        "enable_shift_speaker_beep": False,
        "shift_speaker_volume": 0.45,
    },
    "abs_on_comfort": {
        "macro_gain": 0.95,
        "micro_gain": 0.9,
        "brake_feedback_gain": 1.0,
        "throttle_shift_gain": 0.9,
        "l2_mode": "pulse_abs",
        "l2_base_resistance": 1,
        "l2_max_amp": 4,
        "l2_prelock_start": 0.68,
        "l2_lock_start": 1.10,
        "l2_freq_prelock": 30,
        "l2_freq_lock": 22,
        "enable_r2_traction": True,
        "r2_max_amp": 2,
        "r2_slip_start": 0.60,
        "r2_oversteer_start": 0.72,
        "r2_shift_tap": True,
        "vcm_curb_gain": 1.0,
        "vcm_suspension_gain": 1.0,
        "vcm_shift_thump_gain": 0.9,
        "vcm_surface_gain": 0.8,
        "vcm_tire_scrub_gain": 1.0,
        "vcm_engine_gain": 0.10,
        "enable_shift_cue": True,
        "shift_cue_gain": 1.0,
        "enable_shift_speaker_beep": False,
        "shift_speaker_volume": 0.40,
    },
}

PRESET_META: dict[str, dict[str, str]] = {
    "abs_tc_off_pro": {
        "label_key": "ABS/TC OFF Pro",
        "desc_key": "High-freq micro fingertip warning with zero brake bounce.",
    },
    "pure_vcm_zero_bounce": {
        "label_key": "Pure VCM Zero-Bounce",
        "desc_key": "L2 stays completely free; all lockup cues via stereo grip VCM.",
    },
    "immersion": {
        "label_key": "Immersion",
        "desc_key": "Stronger curb, suspension, shift thump, and road texture.",
    },
    "abs_on_comfort": {
        "label_key": "ABS ON Comfort",
        "desc_key": "Classic pulsed ABS trigger feel with balanced VCM haptics.",
    },
}

GLOBAL_FIELDS = frozenset({
    "udp_host",
    "udp_port",
    "udp_timeout",
    "packet_format",
    "udp_forward_enabled",
    "udp_forward_targets",
    "auto_record",
    "recordings_dir",
    "record_min_seconds",
    "hotkey_toggle",
    "start_minimized",
    "auto_arm_on_game",
    "enable_reconnect",
    "reconnect_interval_s",
    "enable_startup_pulse",
    "controller_lock_serial",
    "audio_device_name",
    "language",
    "auto_car_profiles",
    "hud_enabled",
    "hud_auto_hide",
    "hud_show_delta_shift",
    "hud_show_pedal_trace",
    "hud_opacity",
    "hud_scale",
    "hud_delta_x",
    "hud_delta_y",
    "hud_pedal_x",
    "hud_pedal_y",
    "hotkey_hud_toggle",
})


@dataclass
class Settings:
    # Master controls
    preset_name: str = "abs_tc_off_pro"
    macro_gain: float = 1.0
    micro_gain: float = 1.0
    brake_feedback_gain: float = 0.85
    throttle_shift_gain: float = 0.85

    # L2 anti-bounce brake trigger
    l2_mode: str = "micro_hf_anti_bounce"
    l2_base_resistance: int = 0
    l2_max_amp: int = 1
    l2_prelock_start: float = 0.85
    l2_lock_start: float = 1.12
    l2_freq_prelock: int = 58
    l2_freq_lock: int = 42

    # R2 traction / oversteer trigger
    enable_r2_traction: bool = True
    r2_max_amp: int = 2
    r2_slip_start: float = 0.60
    r2_oversteer_start: float = 0.72
    r2_shift_tap: bool = True

    # VCM audio haptics
    enable_vcm_audio: bool = True
    vcm_fallback_hid_rumble: bool = True
    vcm_curb_gain: float = 1.0
    vcm_suspension_gain: float = 1.0
    vcm_shift_thump_gain: float = 0.9
    vcm_surface_gain: float = 0.8
    vcm_tire_scrub_gain: float = 1.0
    vcm_engine_gain: float = 0.08
    audio_device_name: str = ""

    # Optimal shift advisor
    enable_shift_cue: bool = True
    shift_lead_ms: float = 200.0
    shift_cue_gain: float = 1.0
    shift_min_gear: int = 1
    enable_shift_speaker_beep: bool = False
    shift_speaker_volume: float = 0.40

    # Network & telemetry recorder
    udp_host: str = "127.0.0.1"
    udp_port: int = 5300
    udp_timeout: float = 0.2
    packet_format: str = "dash"
    udp_forward_enabled: bool = False
    udp_forward_targets: list[str] = field(default_factory=lambda: ["127.0.0.1:8000"])
    auto_record: bool = True
    recordings_dir: str = ""
    record_min_seconds: float = 15.0

    # System & quiet residency
    hotkey_toggle: str = "F9"
    hotkey_hud_toggle: str = "F10"
    start_minimized: bool = True
    auto_arm_on_game: bool = True
    enable_reconnect: bool = True
    reconnect_interval_s: float = 2.0
    enable_startup_pulse: bool = False
    controller_lock_serial: str = ""
    language: str = "zh"
    auto_car_profiles: bool = True

    # Minimalist in-game HUD overlay
    hud_enabled: bool = True
    hud_auto_hide: bool = True
    hud_show_delta_shift: bool = True
    hud_show_pedal_trace: bool = True
    hud_opacity: float = 0.85
    hud_scale: float = 1.0
    hud_delta_x: float = 0.50
    hud_delta_y: float = 0.132
    hud_pedal_x: float = 0.50
    hud_pedal_y: float = 0.785


def apply_preset(s: Settings, name: str) -> bool:
    """Apply a built-in preset to tuning fields without changing system settings."""
    preset = PRESETS.get(name)
    if preset is None:
        return False
    for key, val in preset.items():
        if hasattr(s, key) and key not in GLOBAL_FIELDS:
            setattr(s, key, val)
    s.preset_name = name
    return True
