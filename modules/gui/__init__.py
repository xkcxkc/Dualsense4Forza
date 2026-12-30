"""DualSense 图形界面入口。"""
import sys

from PySide6.QtWidgets import QApplication

from lang import set_language
from modules.config import Settings
from modules.engine import RuntimeEngine
from .hotkey import GlobalHotkeyFilter, parse_hotkey
from .main_window import MainWindow
from .tray import TrayController

__all__ = ["MainWindow", "TrayController", "GlobalHotkeyFilter", "parse_hotkey", "run_gui"]


def run_gui(settings: Settings, engine: RuntimeEngine, start_minimized: bool = False,
            replay_path: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    set_language(settings.language)
    window = MainWindow(settings, engine)
    tray = TrayController(settings, engine, window)
    app.aboutToQuit.connect(window.shutdown)
    try:
        window.register_hotkey(settings.hotkey_toggle)
        engine.start()
        if replay_path:
            window.start_replay(replay_path)
        if not start_minimized or not tray.available:
            window.show()
        return app.exec()
    finally:
        window.shutdown()
        app.aboutToQuit.disconnect(window.shutdown)
        window.deleteLater()
