"""Per-car automatic tuning overrides stored in data/car_profiles.json."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from . import paths, preferences

log = logging.getLogger("fmds.car_profiles")

PATH = paths.CAR_PROFILES_PATH


def _resolve_path(path: Optional[Path]) -> Path:
    return Path(path) if path is not None else paths.CAR_PROFILES_PATH


def snapshot_tuning(settings) -> dict:
    """Return a copy of only per-car tuning fields (excluding globals)."""
    return preferences._profile_fields(settings)


def apply_tuning(settings, snap: dict) -> None:
    """Apply a tuning snapshot to settings using preferences type coercion."""
    if not isinstance(snap, dict):
        return
    preferences.apply_snap(settings, snap, preferences._profile_fields(settings))


def load_store(path: Optional[Path] = None) -> dict[str, dict]:
    target = _resolve_path(path)
    if not target.exists():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Could not read car profiles (%s): %s", target.name, exc)
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict] = {}
    for key, val in raw.items():
        if isinstance(val, dict) and str(key).isdigit() and int(key) > 0:
            out[str(int(key))] = dict(val)
    return out


def _write_store(store: dict[str, dict], path: Optional[Path] = None) -> None:
    target = _resolve_path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)
    except OSError as exc:
        log.warning("Could not save car profiles to %s: %s", target, exc)


def get_car(car_ordinal: int, path: Optional[Path] = None) -> dict | None:
    if car_ordinal <= 0:
        return None
    return load_store(path).get(str(int(car_ordinal)))


def save_car(car_ordinal: int, settings, path: Optional[Path] = None) -> None:
    if car_ordinal <= 0:
        return
    store = load_store(path)
    store[str(int(car_ordinal))] = snapshot_tuning(settings)
    _write_store(store, path)


def delete_car(car_ordinal: int, path: Optional[Path] = None) -> bool:
    key = str(int(car_ordinal))
    store = load_store(path)
    if key not in store:
        return False
    del store[key]
    _write_store(store, path)
    return True


def list_car_ordinals(path: Optional[Path] = None) -> list[int]:
    return sorted(int(k) for k in load_store(path).keys())
