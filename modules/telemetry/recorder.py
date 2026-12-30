"""将比赛遥测分段写入兼容分析器的 CSV。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import RLock
from time import monotonic

from ..config import paths
from .packet import CSV_COLUMNS, TelemetryFrame, frame_to_csv_row


@dataclass(frozen=True)
class SessionInfo:
    path: Path
    filename: str
    started_at: str
    car_ordinal: int
    track_ordinal: int
    rows: int
    duration_s: float
    laps: int
    size_bytes: int


class TelemetryRecorder:
    def __init__(
        self,
        output_dir: Path | str | None = None,
        min_seconds: float = 15.0,
        idle_split_s: float = 8.0,
        enabled: bool = True,
    ):
        self._lock = RLock()
        self._output_dir = Path(output_dir) if output_dir else paths.RECORDINGS_DIR
        self._enabled = enabled
        self._min_seconds = min_seconds
        self._idle_split_s = idle_split_s
        self._path: Path | None = None
        self._file = None
        self._writer = None
        self._buffer: list[list] = []
        self._rows = 0
        self._laps: set[int] = set()
        self._car = 0
        self._track = 0
        self._started = 0.0
        self._last_active = 0.0
        self._last_flush = 0.0
        self._idle_since: float | None = None
        self._cache: dict[tuple[Path, int, int], SessionInfo] = {}

    @property
    def recording(self) -> bool:
        with self._lock:
            return self._path is not None

    @property
    def current_rows(self) -> int:
        with self._lock:
            return self._rows

    @property
    def current_duration_s(self) -> float:
        with self._lock:
            return max(0.0, self._last_active - self._started) if self.recording else 0.0

    @property
    def current_path(self) -> Path | None:
        with self._lock:
            return self._path

    def set_output_dir(self, path: Path | str | None) -> None:
        with self._lock:
            self._output_dir = Path(path) if path else paths.RECORDINGS_DIR

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            if not enabled:
                self.stop()
            self._enabled = enabled

    def set_min_seconds(self, min_seconds: float) -> None:
        with self._lock:
            self._min_seconds = min_seconds

    def _start(self, now: float) -> None:
        self._output_dir.mkdir(parents=True, exist_ok=True)
        stem = datetime.now().strftime("Forza_Telemetry_%Y%m%d_%H%M%S")
        index = 0
        while True:
            suffix = f"_{index}" if index else ""
            path = self._output_dir / f"{stem}{suffix}.csv"
            try:
                handle = path.open("x", encoding="utf-8-sig", newline="")
            except FileExistsError:
                index += 1
            else:
                break
        try:
            writer = csv.writer(handle)
            writer.writerow(CSV_COLUMNS)
        except BaseException:
            handle.close()
            path.unlink(missing_ok=True)
            raise
        self._path, self._file, self._writer = path, handle, writer
        self._started = self._last_active = self._last_flush = now
        self._car = self._track = 0

    def push(self, frame: TelemetryFrame, now: float | None = None) -> None:
        now = monotonic() if now is None else now
        with self._lock:
            if not self._enabled:
                return
            if self.recording:
                idle_expired = self._idle_since is not None and now - self._idle_since > self._idle_split_s
                car_changed = frame.car_ordinal and self._car and frame.car_ordinal != self._car
                track_changed = frame.track_ordinal and self._track and frame.track_ordinal != self._track
                if idle_expired or (frame.is_race_on and (car_changed or track_changed)):
                    self.stop()
            if not frame.is_race_on:
                if self.recording and self._idle_since is None:
                    self._idle_since = now
                return
            if not self.recording:
                self._start(now)
            self._idle_since = None
            self._car = self._car or frame.car_ordinal
            self._track = self._track or frame.track_ordinal
            self._buffer.append(frame_to_csv_row(frame))
            self._rows += 1
            self._laps.add(frame.lap_number)
            self._last_active = now
            if len(self._buffer) >= 60 or now - self._last_flush >= 1.0:
                self.flush()

    def flush(self) -> None:
        with self._lock:
            if self._file is not None:
                self._writer.writerows(self._buffer)
                self._buffer.clear()
                self._file.flush()
                self._last_flush = self._last_active

    def stop(self) -> Path | None:
        with self._lock:
            path = self._path
            if path is None:
                return None
            duration = self.current_duration_s
            keep = duration >= self._min_seconds
            if keep:
                self.flush()
            self._file.close()
            self._path = self._file = self._writer = None
            self._idle_since = None
            rows, laps = self._rows, len(self._laps)
            self._rows = 0
            self._laps.clear()
            self._buffer.clear()
            if not keep:
                path.unlink(missing_ok=True)
                return None
            stat = path.stat()
            key = (path, stat.st_mtime_ns, stat.st_size)
            self._cache[key] = _session_info(path, stat.st_size, self._car, self._track, rows, duration, laps)
            return path

    def close(self) -> Path | None:
        return self.stop()

    def recent_sessions(self, limit: int = 50) -> list[SessionInfo]:
        if limit <= 0:
            return []
        with self._lock:
            directory, current = self._output_dir, self._path

        keys = []
        for path in directory.glob("Forza_Telemetry_*.csv"):
            if path != current:
                try:
                    stat = path.stat()
                except OSError:
                    continue
                keys.append((path, stat.st_mtime_ns, stat.st_size))
        keys.sort(key=lambda key: (key[1], key[0].name), reverse=True)

        with self._lock:
            existing = set(keys)
            self._cache = {key: info for key, info in self._cache.items()
                           if key[0].parent != directory or key in existing}
        sessions = []
        for key in keys:
            with self._lock:
                info = self._cache.get(key)
            if info is None:
                try:
                    info = _read_session_info(key[0], key[2])
                except (OSError, ValueError, csv.Error):
                    continue
                if info is None:
                    continue
                with self._lock:
                    self._cache[key] = info
            sessions.append(info)
            if len(sessions) == limit:
                break
        return sessions


def _session_info(
    path: Path, size: int, car: int, track: int, rows: int, duration: float, laps: int
) -> SessionInfo:
    parts = path.stem.split("_")
    try:
        started_at = datetime.strptime("_".join(parts[2:4]), "%Y%m%d_%H%M%S")
    except ValueError:
        started_at = datetime.fromtimestamp(path.stat().st_mtime)
    return SessionInfo(
        path, path.name, started_at.isoformat(timespec="seconds"),
        car, track, rows, duration, laps, size,
    )


def _read_session_info(path: Path, size: int) -> SessionInfo | None:
    car = track = rows = 0
    laps: set[int] = set()
    first_ms = last_ms = 0
    first_race = last_race = 0.0
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, [])
        required = ("CarOrdinal", "TrackOrdinal", "LapNumber", "TimestampMS", "CurrentRaceTime")
        car_col, track_col, lap_col, ms_col, race_col = (header.index(name) for name in required)
        last_col = max(car_col, track_col, lap_col, ms_col, race_col)
        for row in reader:
            if len(row) <= last_col:
                continue
            car = car or int(float(row[car_col] or 0))
            track = track or int(float(row[track_col] or 0))
            laps.add(int(float(row[lap_col] or 0)))
            last_ms = int(float(row[ms_col] or 0))
            last_race = float(row[race_col] or 0)
            if rows == 0:
                first_ms, first_race = last_ms, last_race
            rows += 1
    if rows == 0:
        return None
    elapsed_ms = last_ms - first_ms
    if elapsed_ms < -(1 << 31):
        elapsed_ms += 1 << 32
    duration = elapsed_ms / 1000 if elapsed_ms > 0 else max(0.0, last_race - first_race)
    return _session_info(path, size, car, track, rows, duration, len(laps))
