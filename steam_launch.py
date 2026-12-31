"""Silent Steam Launch Options wrapper for Forza Motorsport DualSense v2.

Usage in Steam Launch Options:
    "<repo>/.venv/Scripts/pythonw.exe" "<repo>/steam_launch.py" %command%

Uses pure stdlib so startup overhead is negligible (<30 ms), starts `main.py --minimized`
detached with zero console window, and runs the game executable directly as a child
process with its native working directory so Steam Input / Steam Overlay / cloud saves
continue working cleanly.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def build_steam_launch_option(root: Path | None = None) -> str:
    """Return the exact ready-to-paste Steam Launch Options string."""
    base = Path(root) if root is not None else ROOT
    venv_pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    exe = venv_pythonw if venv_pythonw.is_file() else Path(sys.executable)
    launcher = base / "steam_launch.py"
    return f'"{exe}" "{launcher}" %command%'


def normalize_game_argv(argv: list[str]) -> list[str]:
    """Strip stray surrounding quotes around argv[0] while keeping flags intact."""
    if not argv:
        return []
    first = argv[0].strip()
    if len(first) >= 2 and first[0] == first[-1] and first[0] in ('"', "'"):
        first = first[1:-1]
    return [first, *argv[1:]]


def launch_companion_silent(root: Path | None = None) -> None:
    """Spawn `main.py --minimized` silently and detached from the game's job."""
    base = Path(root) if root is not None else ROOT
    venv_pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    exe = venv_pythonw if venv_pythonw.is_file() else Path(sys.executable)
    main_py = base / "main.py"
    if not main_py.is_file():
        return
    cmd = [str(exe), str(main_py), "--minimized"]
    common = dict(
        cwd=str(base),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    if sys.platform == "win32":
        base_flags = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(cmd, creationflags=base_flags | _CREATE_BREAKAWAY_FROM_JOB, **common)
            return
        except (PermissionError, OSError):
            subprocess.Popen(cmd, creationflags=base_flags, **common)
            return
    subprocess.Popen(cmd, start_new_session=True, **common)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        launch_companion_silent(ROOT)
    except Exception:
        # Never block game launch if the companion fails to start.
        pass

    game_cmd = normalize_game_argv(args)
    if not game_cmd:
        return 0
    game_path = Path(game_cmd[0])
    game_cwd = str(game_path.parent) if game_path.is_file() else None
    proc = subprocess.Popen(game_cmd, cwd=game_cwd)
    return int(proc.wait())


if __name__ == "__main__":
    raise SystemExit(main())
