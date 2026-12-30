"""在后台轮询 Forza 进程并提供缓存结果。"""

from __future__ import annotations

from threading import Lock, Thread
from time import monotonic

import psutil


def _normalize_name(name: str) -> str:
    return name.casefold().removesuffix(".exe")


class GameProcessWatcher:
    def __init__(
        self,
        process_names: tuple[str, ...] = ("forzamotorsport", "forza_steamworks", "forza_gaming"),
        poll_interval_s: float = 2.0,
    ):
        self._names = {_normalize_name(name) for name in process_names}
        self._poll_interval_s = poll_interval_s
        self._last_poll: float | None = None
        self._running = False
        self._polling = False
        self._lock = Lock()

    def is_game_running(self, now: float | None = None) -> bool:
        """返回最近一次轮询的结果，首次轮询完成前返回 False。"""
        now = monotonic() if now is None else now
        with self._lock:
            if not self._polling and (self._last_poll is None or now - self._last_poll >= self._poll_interval_s):
                self._polling = True
                self._last_poll = now
                try:
                    Thread(target=self._poll, daemon=True, name="Forza 进程检测").start()
                except RuntimeError:
                    self._polling = False
            return self._running

    def _poll(self) -> None:
        running = False
        try:
            for process in psutil.process_iter(["name"]):
                try:
                    name = process.info.get("name")
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
                if name:
                    norm = _normalize_name(name)
                    if any(token in norm for token in self._names):
                        running = True
                        break
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return
        else:
            with self._lock:
                self._running = running
        finally:
            with self._lock:
                self._polling = False
