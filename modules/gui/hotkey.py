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
    """Support one or more named global hotkey slots on a single native filter."""

    def __init__(self, callback):
        super().__init__()
        self.callback = callback
        self._slots: dict[str, tuple[int, int, tuple[int, int], object]] = {}
        self._slot_bases: dict[str, int] = {"default": 0x4610, "hud": 0x4612}
        self._next_base = 0x4614
        self._filter_installed = False

    @staticmethod
    def supported():
        return (sys.platform == "win32" and QApplication.instance() is not None
                and os.getenv("QT_QPA_PLATFORM", "").lower() != "offscreen"
                and QApplication.platformName() != "offscreen")

    def _base_for(self, slot: str) -> int:
        if slot not in self._slot_bases:
            self._slot_bases[slot] = self._next_base
            self._next_base += 2
        return self._slot_bases[slot]

    def _ensure_filter(self, installed: bool) -> None:
        app = QApplication.instance()
        if app is None:
            self._filter_installed = False
            return
        if installed and not self._filter_installed:
            app.installNativeEventFilter(self)
            self._filter_installed = True
        elif not installed and self._filter_installed:
            app.removeNativeEventFilter(self)
            self._filter_installed = False

    def register(self, hwnd: int, spec: str) -> bool:
        return self.register_slot("default", hwnd, spec, self.callback)

    def register_slot(self, slot: str, hwnd: int, spec: str, callback) -> bool:
        keys = parse_hotkey(spec)
        if not keys or not hwnd or not self.supported():
            log.warning("当前窗口或平台无法注册快捷键 %s (%s)", spec, slot)
            return False
        existing = self._slots.get(slot)
        if existing is not None and existing[1] == hwnd and existing[2] == keys:
            self._slots[slot] = (existing[0], hwnd, keys, callback)
            self._ensure_filter(True)
            return True
        # 先尝试新 ID，注册失败时保留原快捷键。
        new_id = (existing[0] ^ 1) if existing is not None else self._base_for(slot)
        try:
            if not ctypes.windll.user32.RegisterHotKey(
                    wintypes.HWND(hwnd), new_id, keys[0] | 0x4000, keys[1]):
                log.warning("系统拒绝注册快捷键 %s (%s)", spec, slot)
                return False
        except (OSError, AttributeError, TypeError, OverflowError, ctypes.ArgumentError):
            log.warning("注册快捷键失败 %s (%s)", spec, slot)
            return False
        if existing is not None:
            try:
                if not ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(existing[1]), existing[0]):
                    log.warning("注销旧快捷键失败 (%s)", slot)
            except (OSError, AttributeError):
                log.warning("系统快捷键服务不可用")
        self._slots[slot] = (new_id, hwnd, keys, callback)
        self._ensure_filter(True)
        return True

    def unregister_slot(self, slot: str) -> None:
        existing = self._slots.pop(slot, None)
        if existing is None:
            return
        hotkey_id, hwnd, _, _ = existing
        try:
            if not ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(hwnd), hotkey_id):
                log.warning("注销快捷键失败 (%s)", slot)
        except (OSError, AttributeError):
            log.warning("系统快捷键服务不可用")
        if not self._slots:
            self._ensure_filter(False)

    def unregister(self) -> None:
        for slot in list(self._slots.keys()):
            self.unregister_slot(slot)
        self._ensure_filter(False)

    def nativeEventFilter(self, eventType, message):
        if self._slots and message and bytes(eventType) in (
                b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                for hotkey_id, hwnd, _, callback in list(self._slots.values()):
                    if msg.wParam == hotkey_id and msg.hWnd == hwnd:
                        callback()
                        return True, 0
        return False, 0
