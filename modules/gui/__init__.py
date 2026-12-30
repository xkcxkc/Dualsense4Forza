"""DualSense 图形界面入口。"""
import sys

from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication

from lang import set_language
from modules.config import Settings
from modules.engine import RuntimeEngine
from .hotkey import GlobalHotkeyFilter, parse_hotkey
from .main_window import MainWindow
from .tray import TrayController

IPC_SERVER_NAME = "ForzaMotorsportDualSense_v2_IPC"

__all__ = [
    "IPC_SERVER_NAME",
    "MainWindow",
    "TrayController",
    "GlobalHotkeyFilter",
    "parse_hotkey",
    "start_ipc_server",
    "run_gui",
]


def start_ipc_server(window: MainWindow, server_name: str = IPC_SERVER_NAME) -> QLocalServer:
    """Listen for SHOW commands from secondary launches so the existing window pops up."""
    QLocalServer.removeServer(server_name)
    server = QLocalServer(window)

    def _on_new_connection():
        while server.hasPendingConnections():
            sock = server.nextPendingConnection()
            if sock is None:
                continue

            def _handle_read(s=sock):
                data = bytes(s.readAll()).decode("utf-8", errors="ignore")
                if "SHOW" in data.upper():
                    window.open_dashboard()
                s.disconnectFromServer()
                s.deleteLater()

            if sock.bytesAvailable() > 0:
                _handle_read()
            else:
                sock.readyRead.connect(_handle_read)
                sock.disconnected.connect(sock.deleteLater)

    server.newConnection.connect(_on_new_connection)
    server.listen(server_name)
    return server


def run_gui(settings: Settings, engine: RuntimeEngine, start_minimized: bool = False,
            replay_path: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    set_language(settings.language)
    window = MainWindow(settings, engine)
    tray = TrayController(settings, engine, window)
    ipc_server = start_ipc_server(window)
    app.aboutToQuit.connect(window.shutdown)
    try:
        window.register_hotkey(settings.hotkey_toggle)
        window.register_hud_hotkey(settings.hotkey_hud_toggle)
        engine.start()
        if replay_path:
            window.start_replay(replay_path)
        if not start_minimized or not tray.available:
            window.show()
        return app.exec()
    finally:
        ipc_server.close()
        QLocalServer.removeServer(IPC_SERVER_NAME)
        window.shutdown()
        app.aboutToQuit.disconnect(window.shutdown)
        window.deleteLater()
