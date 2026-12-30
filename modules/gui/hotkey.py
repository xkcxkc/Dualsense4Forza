"""通过系统消息接收全局快捷键。"""
import ctypes
import logging
import os
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication

log = logging.getLogger(__name__)
WM_HOTKEY = 0x0312
_MODS = {"alt": 1, "ctrl": 2, "control": 2, "shift": 4, "win": 8, "meta": 8}
_KEYS = {
    "pause": 0x13, "scrolllock": 0x91, "insert": 45, "home": 36, "end": 35,
    "delete": 46, "pageup": 33, "pagedown": 34, "space": 32, "tab": 9,
    "enter": 13, "escape": 27, "esc": 27, "left": 37, "up": 38,
    "right": 39, "down": 40, "backspace": 8, "numlock": 144,
    **{f"f{i}": 111 + i for i in range(1, 25)},
}


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    *parts, key = [part.strip().lower() for part in spec.split("+")]
    mods = 0
    for part in parts:
        flag = _MODS.get(part)
        if not flag or mods & flag:
            return None
        mods |= flag
    if mods and len(key) == 1 and key.isascii() and key.isalnum():
        return mods, ord(key.upper())
    if key in _KEYS:
        return mods, _KEYS[key]
    return None


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback
        self._binding = None
        self._id = 0x4610

    @staticmethod
    def supported():
        return (sys.platform == "win32" and QApplication.instance() is not None
                and os.getenv("QT_QPA_PLATFORM", "").lower() != "offscreen"
                and QApplication.platformName() != "offscreen")

    def register(self, hwnd: int, spec: str) -> bool:
        keys = parse_hotkey(spec)
        if not keys or not hwnd or not self.supported():
            log.warning("当前窗口或平台无法注册快捷键 %s", spec)
            return False
        if self._binding == (hwnd, keys):
            return True
        # 先尝试新组合，注册失败时保留原快捷键。
        new_id = self._id ^ 1
        try:
            if not ctypes.windll.user32.RegisterHotKey(
                    wintypes.HWND(hwnd), new_id, keys[0] | 0x4000, keys[1]):
                log.warning("系统拒绝注册快捷键 %s", spec)
                return False
        except (OSError, AttributeError, TypeError, OverflowError, ctypes.ArgumentError):
            log.warning("注册快捷键失败 %s", spec)
            return False
        self.unregister()
        self._id = new_id
        self._binding = hwnd, keys
        QApplication.instance().installNativeEventFilter(self)
        return True

    def unregister(self):
        if self._binding is None:
            return
        hwnd, _ = self._binding
        self._binding = None
        if QApplication.instance():
            QApplication.instance().removeNativeEventFilter(self)
        try:
            if not ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(hwnd), self._id):
                log.warning("注销快捷键失败")
        except (OSError, AttributeError):
            log.warning("系统快捷键服务不可用")

    def nativeEventFilter(self, eventType, message):
        if self._binding and message and bytes(eventType) in (
                b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self._id and msg.hWnd == self._binding[0]:
                self.callback()
                return True, 0
        return False, 0
