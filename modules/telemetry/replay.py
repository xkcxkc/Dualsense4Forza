"""从 CSV 按遥测时间回放比赛。"""

from __future__ import annotations

import csv
import math
from itertools import islice
from pathlib import Path
from time import monotonic

from .packet import TelemetryFrame, csv_row_to_frame

_DEFAULT_INTERVAL = 1 / 60


def read_csv_frames(path: Path | str, limit: int | None = None) -> list[TelemetryFrame]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        selected = rows if limit is None else islice(rows, max(0, limit))
        return [csv_row_to_frame(row) for row in selected]


def _frame_interval(previous: TelemetryFrame, current: TelemetryFrame) -> float:
    elapsed_ms = current.timestamp_ms - previous.timestamp_ms
    if elapsed_ms < -(1 << 31):
        elapsed_ms += 1 << 32
    if elapsed_ms > 0:
        return elapsed_ms / 1000
    elapsed_race = current.current_race_time - previous.current_race_time
    return elapsed_race if math.isfinite(elapsed_race) and elapsed_race > 0 else _DEFAULT_INTERVAL


class CSVReplaySource:
    def __init__(self):
        self._frames: list[TelemetryFrame] = []
        self._path: Path | None = None
        self._index = 0
        self._paused = False
        self._speed = 1.0
        self._loop = False
        self._last_poll: float | None = None
        self._remaining = 0.0

    @property
    def loaded(self) -> bool:
        return bool(self._frames)

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def loop(self) -> bool:
        return self._loop

    @property
    def index(self) -> int:
        return self._index

    @property
    def total_frames(self) -> int:
        return len(self._frames)

    @property
    def progress(self) -> float:
        return self._index / self.total_frames if self.loaded else 0.0

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def frames(self) -> list[TelemetryFrame]:
        return self._frames

    def load(self, path: Path | str) -> int:
        path = Path(path)
        self._frames = read_csv_frames(path)
        self._path = path
        self._paused = False
        self.seek(0)
        return self.total_frames

    def seek(self, index: int) -> None:
        self._index = min(max(0, index), max(0, self.total_frames - 1))
        self._last_poll = None
        self._remaining = 0.0

    def set_speed(self, speed: float) -> None:
        self._speed = min(4.0, max(0.25, speed))

    def set_paused(self, paused: bool) -> None:
        if paused != self._paused:
            self._paused = paused
            self._remaining = max(0.0, self._remaining)
            self._last_poll = None

    def set_loop(self, loop: bool) -> None:
        self._loop = loop

    def next_frame(self, now_monotonic: float | None = None) -> TelemetryFrame | None:
        if not self.loaded or self._paused:
            return None
        if self._index == self.total_frames and not self._loop:
            return None

        now = monotonic() if now_monotonic is None else now_monotonic
        if self._last_poll is not None:
            self._remaining -= max(0.0, now - self._last_poll) * self._speed
        self._last_poll = now
        if self._remaining > 1e-9:
            return None

        if self._index == self.total_frames:
            self._index = 0
        frame = self._frames[self._index]
        self._index += 1
        if self._index < self.total_frames:
            self._remaining += _frame_interval(frame, self._frames[self._index])
        else:
            self._remaining = max(0.0, self._remaining + _DEFAULT_INTERVAL)
        return frame

    def close(self) -> None:
        self._frames = []
        self._path = None
        self._paused = False
        self.seek(0)
