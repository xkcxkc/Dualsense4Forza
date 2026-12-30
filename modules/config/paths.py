"""Single source of truth for filesystem paths in Forza Motorsport DualSense v2."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

if getattr(sys, "frozen", False):
    DATA = Path(sys.executable).resolve().parent / "data"
else:
    DATA = ROOT / "data"

RECORDINGS_DIR = DATA / "recordings"
CAR_DYNO_CACHE = DATA / "car_dyno_cache.json"
LAP_REF_CACHE = DATA / "lap_ref_cache.json"
CAR_PROFILES_PATH = DATA / "car_profiles.json"
PREFS_PATH = DATA / "user_preferences.json"
CRASH_LOG = DATA / "crash.log"

PYPROJECT = ROOT / "pyproject.toml"
LANG = ROOT / "lang"
ICON_ICO = DATA / "icon.ico"
ICON_PNG = DATA / "icon.png"
