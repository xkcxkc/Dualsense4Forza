"""Forza Motorsport DualSense v2 - main entry point."""
from __future__ import annotations

import argparse
import ctypes
import logging
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from modules.config import PreferencesError, Settings, paths, preferences
from modules.engine import RuntimeEngine

log = logging.getLogger("fmds")

CRASH_LOG = paths.CRASH_LOG
_MUTEX_NAME = "Local\\ForzaMotorsportDualSense_v2"
_IPC_SERVER_NAME = "ForzaMotorsportDualSense_v2_IPC"
_ERROR_ALREADY_EXISTS = 183
_mutex_handle = None


def _install_excepthook() -> None:
    def _hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        try:
            paths.DATA.mkdir(parents=True, exist_ok=True)
            with open(CRASH_LOG, "w", encoding="utf-8") as f:
                f.write(f"Crash at {datetime.now():%Y-%m-%d %H:%M:%S}\n\n")
                traceback.print_exception(exc_type, exc, tb, file=f)
        except OSError:
            pass
        log.critical("Unhandled exception", exc_info=(exc_type, exc, tb))

    sys.excepthook = _hook


def _acquire_single_instance() -> bool:
    """Return True if this is the only running GUI instance on Windows."""
    global _mutex_handle
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
        if not handle:
            return True
        if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        _mutex_handle = handle
        return True
    except Exception:
        return True


def _release_single_instance() -> None:
    global _mutex_handle
    if sys.platform == "win32" and _mutex_handle:
        try:
            ctypes.windll.kernel32.CloseHandle(_mutex_handle)
        except Exception:
            pass
        _mutex_handle = None


def _setup_logging(debug: bool = False, gui: bool = False) -> None:
    level = logging.DEBUG if debug else logging.INFO
    handlers: list[logging.Handler] = []
    if not gui or sys.stderr is not None:
        try:
            handlers.append(logging.StreamHandler(sys.stderr))
        except Exception:
            pass
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
        force=True,
    )


def _load_settings(args: argparse.Namespace) -> Settings:
    s = Settings()
    try:
        preferences.load(s)
    except PreferencesError as e:
        log.warning("Preferences invalid (%s); backing up and resetting to defaults.", e)
        preferences.reset_file()
        preferences.load(s)

    if args.host is not None:
        s.udp_host = args.host
    if args.port is not None:
        s.udp_port = args.port
    if args.format is not None:
        s.packet_format = args.format
    return s


def _wake_existing_instance() -> bool:
    """Ask an already-running GUI instance to open its dashboard window."""
    try:
        from PySide6.QtNetwork import QLocalSocket

        sock = QLocalSocket()
        sock.connectToServer(_IPC_SERVER_NAME)
        if not sock.waitForConnected(500):
            return False
        sock.write(b"SHOW\n")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    except Exception:
        return False


def _run_headless(engine: RuntimeEngine, replay_path: str | None) -> int:
    engine.start()
    try:
        if replay_path:
            target = Path(replay_path)
            count = engine.start_replay(target, speed=1.0, loop=False)
            engine.set_armed(True, user_initiated=True)
            log.info("Headless replay started: %s (%d frames)", target, count)
        else:
            log.info("Headless mode running (UDP listener active). Press Ctrl+C to quit.")
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("Stopping headless mode...")
    finally:
        engine.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Forza Motorsport DualSense v2")
    p.add_argument("--minimized", action="store_true", help="Start hidden in the system tray")
    p.add_argument("--show", action="store_true", help="Force showing the dashboard window")
    p.add_argument("--no-gui", action="store_true", help="Run headless without Qt GUI")
    p.add_argument("--replay", default=None, help="Replay a 90-column Forza CSV immediately")
    p.add_argument("--host", default=None, help="Override UDP bind address")
    p.add_argument("--port", type=int, default=None, help="Override UDP listen port")
    p.add_argument("--format", choices=["sled", "dash"], default=None, help="Override packet format")
    p.add_argument("--debug", action="store_true", help="Enable verbose debug logging")
    args = p.parse_args(argv)

    _install_excepthook()
    _setup_logging(debug=args.debug, gui=not args.no_gui)

    settings = _load_settings(args)
    if args.replay and not Path(args.replay).is_file():
        log.error("Replay CSV not found: %s", args.replay)
        return 1

    if args.no_gui:
        engine = RuntimeEngine(settings)
        return _run_headless(engine, args.replay)

    if not _acquire_single_instance():
        if not args.minimized:
            woke = _wake_existing_instance()
            log.info("Existing instance notified to show dashboard: %s", woke)
        else:
            log.info("Another instance of Forza Motorsport DualSense v2 is already running.")
        return 0

    engine = RuntimeEngine(settings)
    try:
        from modules.gui import run_gui

        if args.show or args.replay:
            start_minimized = False
        elif args.minimized:
            start_minimized = True
        else:
            start_minimized = bool(settings.start_minimized)
        return int(run_gui(settings, engine, start_minimized=start_minimized, replay_path=args.replay) or 0)
    finally:
        engine.stop()
        _release_single_instance()


if __name__ == "__main__":
    raise SystemExit(main())
