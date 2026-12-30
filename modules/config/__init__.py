"""Settings model plus v2 persistence (preferences, profiles, presets)."""
from . import paths, preferences, profiles
from .preferences import PreferencesError
from .settings import PRESET_META, PRESETS, VALID_L2_MODES, Settings, apply_preset

__all__ = [
    "Settings",
    "PRESETS",
    "PRESET_META",
    "VALID_L2_MODES",
    "apply_preset",
    "paths",
    "preferences",
    "profiles",
    "PreferencesError",
]
