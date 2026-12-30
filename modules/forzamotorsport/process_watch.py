"""Poll-based watcher for the game process."""
import logging
import time

log = logging.getLogger("fmds")


class ProcessWatcher:
    """Watches for the game process and signals when it exits."""

    def __init__(self, process_name_contains: tuple = ("forzamotorsport",), poll_interval_s: float = 2.0):
        self.process_name_contains = tuple(s.lower() for s in process_name_contains)
        self.poll_interval_s = poll_interval_s
        self._last_check = 0.0
        self._was_running = False

    def _find_game_process(self) -> bool:
        """Check if any process matching the game name is running."""
        try:
            import psutil
            for proc in psutil.process_iter(['name']):
                try:
                    name = proc.info['name'].lower()
                    if any(s in name for s in self.process_name_contains):
                        return True
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except ImportError:
            # psutil not available - assume game is running
            return True
        return False

    def should_exit(self) -> bool:
        """Return True if the game was running but has now exited."""
        now = time.monotonic()
        if now - self._last_check < self.poll_interval_s:
            return False
        self._last_check = now

        running = self._find_game_process()
        if self._was_running and not running:
            return True
        self._was_running = running
        return False
