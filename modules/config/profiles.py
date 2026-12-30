"""Named Settings snapshots managed inside user_preferences.json (schema v2)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from . import preferences

log = logging.getLogger("fmds.config")


def load_store(path: Optional[Path] = None) -> dict:
    raw = preferences._read(path)
    return {
        "active": raw.get("active_profile", "") or "",
        "profiles": raw.get("profiles", {}) or {},
    }


def list_names(store: dict) -> list[str]:
    names = list(store.get("profiles", {}).keys())
    rest = sorted((n for n in names if n != preferences.DEFAULT_PROFILE_NAME), key=str.lower)
    if preferences.DEFAULT_PROFILE_NAME in names:
        return [preferences.DEFAULT_PROFILE_NAME] + rest
    return rest


def _unique_name(name: str, taken: dict) -> str:
    if name not in taken:
        return name
    i = 1
    while f"{name}{i}" in taken:
        i += 1
    return f"{name}{i}"


def _persist(profs: dict, active: str, path: Optional[Path] = None) -> None:
    raw = preferences._read(path)
    raw["schema_version"] = preferences.SCHEMA_VERSION
    raw["profiles"] = profs
    raw["active_profile"] = active
    raw.setdefault("globals", {})
    preferences._write(raw, path)


def save_as(name: str, s, path: Optional[Path] = None) -> str:
    name = name.strip()
    if not name:
        return ""
    store = load_store(path)
    final = _unique_name(name, store["profiles"])
    store["profiles"][final] = preferences._profile_fields(s)
    store["active"] = final
    _persist(store["profiles"], store["active"], path)
    return final


def apply(name: str, s, path: Optional[Path] = None) -> bool:
    store = load_store(path)
    snap = store["profiles"].get(name)
    if snap is None:
        return False
    preferences._apply_snap(s, snap, preferences._profile_fields(s))
    _persist(store["profiles"], name, path)
    return True


def delete(name: str, path: Optional[Path] = None) -> bool:
    store = load_store(path)
    profs = store["profiles"]
    if name not in profs or name == preferences.DEFAULT_PROFILE_NAME:
        return False
    del profs[name]
    active = store["active"]
    if active == name:
        active = (
            preferences.DEFAULT_PROFILE_NAME
            if preferences.DEFAULT_PROFILE_NAME in profs
            else next(iter(sorted(profs.keys(), key=str.lower)), "")
        )
    _persist(profs, active, path)
    return True


def rename(old: str, new: str, path: Optional[Path] = None) -> str:
    new = new.strip()
    if not new or old == new or old == preferences.DEFAULT_PROFILE_NAME:
        return ""
    store = load_store(path)
    profs = store["profiles"]
    if old not in profs:
        return ""
    final = _unique_name(new, {k: v for k, v in profs.items() if k != old})
    profs_new = {(final if k == old else k): v for k, v in profs.items()}
    active = final if store["active"] == old else store["active"]
    _persist(profs_new, active, path)
    return final
