"""Persist v2 Settings as profiles and globals in user_preferences.json.

Schema v2:
    {
      "schema_version": 2,
      "version": "2.0.0",
      "active_profile": "Default",
      "globals": { ... },
      "profiles": {
        "Default": { ... }
      }
    }

Automatically migrates v0/v1 files while preserving only safe connection/system
fields (`udp_port`, `udp_host`, `packet_format`, `language`,
`controller_lock_serial`, `reconnect_interval_s`) and discarding broken v1
trigger/haptics defaults.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Optional

from . import paths
from .settings import GLOBAL_FIELDS, VALID_L2_MODES

log = logging.getLogger("fmds.config")

PATH = paths.PREFS_PATH
PYPROJECT = paths.PYPROJECT
SCHEMA_VERSION = 2
DEFAULT_PROFILE_NAME = "Default"

_SIMPLE = (bool, int, float, str)
_SAFE_V1_GLOBALS = (
    "udp_port",
    "udp_host",
    "packet_format",
    "language",
    "controller_lock_serial",
    "reconnect_interval_s",
)


class PreferencesError(Exception):
    """Raised when user_preferences.json cannot be parsed or is invalid."""


def _resolve_path(path: Optional[Path]) -> Path:
    return Path(path) if path is not None else PATH


def _version() -> str:
    try:
        m = re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"', PYPROJECT.read_text(encoding="utf-8"))
        return m.group(1) if m else ""
    except OSError:
        return ""


def _is_str_list(val: object) -> bool:
    return isinstance(val, list) and all(isinstance(item, str) for item in val)


def _fields(s) -> dict:
    out: dict = {}
    for k, v in vars(s).items():
        if isinstance(v, _SIMPLE):
            out[k] = v
        elif _is_str_list(v):
            out[k] = list(v)
    return out


def _profile_fields(s) -> dict:
    return {k: v for k, v in _fields(s).items() if k not in GLOBAL_FIELDS}


def _global_fields(s) -> dict:
    return {k: v for k, v in _fields(s).items() if k in GLOBAL_FIELDS}


def _coerce_value(current, raw):
    if isinstance(current, bool):
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            return bool(raw)
        if isinstance(raw, str):
            low = raw.strip().lower()
            if low in ("true", "1", "yes", "on"):
                return True
            if low in ("false", "0", "no", "off"):
                return False
        raise ValueError(f"Cannot coerce {raw!r} to bool")
    if isinstance(current, int):
        if isinstance(raw, bool):
            raise ValueError(f"Refusing to coerce bool {raw!r} to int")
        return int(raw)
    if isinstance(current, float):
        if isinstance(raw, bool):
            raise ValueError(f"Refusing to coerce bool {raw!r} to float")
        return float(raw)
    if isinstance(current, str):
        return str(raw)
    if _is_str_list(current):
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        if isinstance(raw, str):
            return [part.strip() for part in raw.split(",") if part.strip()]
        raise ValueError(f"Cannot coerce {raw!r} to list[str]")
    raise ValueError(f"Unsupported field type: {type(current).__name__}")


def _apply_snap(s, snap: dict, fields: dict) -> None:
    """Copy values from `snap` into `s`, coerced safely to each field's type."""
    for k, current in fields.items():
        if k not in snap:
            continue
        try:
            coerced = _coerce_value(current, snap[k])
        except (TypeError, ValueError):
            continue
        if k == "l2_mode" and coerced not in VALID_L2_MODES:
            continue
        if k == "packet_format":
            low = str(coerced).lower()
            if low not in ("dash", "sled"):
                continue
            coerced = low
        setattr(s, k, coerced)


apply_snap = _apply_snap


def _read_raw(path: Optional[Path] = None) -> dict:
    target = _resolve_path(path)
    if not target.exists():
        return {}
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as e:
        raise PreferencesError(f"Could not read {target.name}: {e}") from e
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise PreferencesError(f"{target.name} is corrupted ({e.msg} at line {e.lineno}).") from e
    if not isinstance(data, dict):
        raise PreferencesError(f"{target.name} must contain a JSON object at the top level.")
    return data


def _read(path: Optional[Path] = None) -> dict:
    try:
        return _read_raw(path)
    except PreferencesError as e:
        log.warning("%s Falling back to defaults.", e)
        return {}


def _write(raw: dict, path: Optional[Path] = None) -> None:
    target = _resolve_path(path)
    raw["schema_version"] = SCHEMA_VERSION
    raw["version"] = _version()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)
    except OSError as e:
        log.warning("Could not save preferences to %s: %s", target, e)


def _extract_safe_v1_value(raw: dict, key: str):
    globals_block = raw.get("globals")
    if isinstance(globals_block, dict) and key in globals_block:
        return globals_block[key]
    profiles_block = raw.get("profiles")
    active = raw.get("active_profile")
    if isinstance(profiles_block, dict):
        if isinstance(active, str) and isinstance(profiles_block.get(active), dict):
            if key in profiles_block[active]:
                return profiles_block[active][key]
        for prof in profiles_block.values():
            if isinstance(prof, dict) and key in prof:
                return prof[key]
    if key in raw:
        return raw[key]
    return None


def _migrate_to_v2(raw: dict, s) -> dict:
    """Build a clean v2 dict from an empty, v0 flat, or v1 preferences dict."""
    defaults = type(s)()
    default_globals = _global_fields(defaults)
    default_profile = _profile_fields(defaults)

    new_globals = dict(default_globals)
    for k in _SAFE_V1_GLOBALS:
        val = _extract_safe_v1_value(raw, k)
        if val is None:
            continue
        try:
            coerced = _coerce_value(default_globals[k], val)
        except (TypeError, ValueError):
            continue
        if k == "packet_format":
            low = str(coerced).lower()
            if low not in ("dash", "sled"):
                continue
            coerced = low
        if k == "reconnect_interval_s":
            coerced = max(0.5, min(60.0, float(coerced)))
        new_globals[k] = coerced

    valid_profile_keys = set(default_profile.keys())
    new_profiles: dict[str, dict] = {DEFAULT_PROFILE_NAME: dict(default_profile)}
    old_profiles = raw.get("profiles")
    if isinstance(old_profiles, dict):
        for name, snap in old_profiles.items():
            if name == DEFAULT_PROFILE_NAME or not isinstance(snap, dict):
                continue
            migrated = dict(default_profile)
            for k, v in snap.items():
                if k in valid_profile_keys:
                    try:
                        coerced = _coerce_value(default_profile[k], v)
                        if k == "l2_mode" and coerced not in VALID_L2_MODES:
                            continue
                        migrated[k] = coerced
                    except (TypeError, ValueError):
                        continue
            new_profiles[str(name)] = migrated

    active = raw.get("active_profile")
    if not isinstance(active, str) or active not in new_profiles:
        active = DEFAULT_PROFILE_NAME

    return {
        "schema_version": SCHEMA_VERSION,
        "version": _version(),
        "active_profile": active,
        "globals": new_globals,
        "profiles": new_profiles,
    }


def _ensure_active(raw: dict, s) -> dict:
    if raw.get("schema_version") != SCHEMA_VERSION:
        return _migrate_to_v2(raw, s)
    defaults = type(s)()
    raw.setdefault("profiles", {})
    raw.setdefault("active_profile", "")
    raw.setdefault("globals", {})
    if not isinstance(raw["profiles"], dict):
        raw["profiles"] = {}
    if not isinstance(raw["globals"], dict):
        raw["globals"] = {}
    if not raw["profiles"]:
        raw["profiles"][DEFAULT_PROFILE_NAME] = _profile_fields(defaults)
        raw["active_profile"] = DEFAULT_PROFILE_NAME
    elif raw["active_profile"] not in raw["profiles"]:
        raw["active_profile"] = (
            DEFAULT_PROFILE_NAME
            if DEFAULT_PROFILE_NAME in raw["profiles"]
            else sorted(raw["profiles"].keys(), key=str.lower)[0]
        )
    for k, v in _global_fields(defaults).items():
        raw["globals"].setdefault(k, list(v) if isinstance(v, list) else v)
    return raw


def load(s, path: Optional[Path] = None) -> None:
    """Read preferences from disk, migrating v0/v1 to v2 automatically."""
    raw = _read_raw(path)
    migrated = raw.get("schema_version") != SCHEMA_VERSION
    raw = _ensure_active(raw, s)
    if DEFAULT_PROFILE_NAME not in raw["profiles"]:
        raw["profiles"][DEFAULT_PROFILE_NAME] = _profile_fields(type(s)())
    if migrated or not _resolve_path(path).exists():
        _write(raw, path)
    snap = dict(raw["globals"])
    snap.update(raw["profiles"][raw["active_profile"]])
    _apply_snap(s, snap, _fields(s))


def reset_file(path: Optional[Path] = None) -> None:
    """Back up the existing file (if any) and delete it so load() rebuilds cleanly."""
    target = _resolve_path(path)
    if target.exists():
        backup = target.with_suffix(target.suffix + ".bak")
        try:
            backup.write_bytes(target.read_bytes())
            log.info("Backed up old preferences to %s", backup.name)
        except OSError as e:
            log.warning("Could not back up %s: %s", target.name, e)
        try:
            target.unlink()
        except OSError as e:
            log.warning("Could not delete %s: %s", target.name, e)


def save(s, path: Optional[Path] = None) -> None:
    """Persist the current Settings into the active profile and globals."""
    try:
        raw = _ensure_active(_read(path), s)
        raw["profiles"][raw["active_profile"]] = _profile_fields(s)
        raw["globals"].update(_global_fields(s))
        _write(raw, path)
    except Exception as e:
        log.warning("preferences.save failed: %s", e)


def reset(s, path: Optional[Path] = None) -> None:
    """Restore active profile fields to v2 defaults while keeping globals intact."""
    defaults = type(s)()
    for k in _profile_fields(s):
        if hasattr(defaults, k):
            val = getattr(defaults, k)
            setattr(s, k, list(val) if isinstance(val, list) else val)
    save(s, path)
