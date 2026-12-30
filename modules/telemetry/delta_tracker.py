"""Live reference-lap delta tracker with per (track, car, PI) PB cache."""
from __future__ import annotations

import csv
import json
import logging
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from modules.config import paths
from .packet import TelemetryFrame, csv_row_to_frame

log = logging.getLogger("fmds.delta")

STEP_M = 10.0


@dataclass(slots=True)
class DeltaState:
    has_ref: bool = False
    delta_s: float = 0.0
    delta_trend: float = 0.0
    ref_lap_time_s: float = 0.0
    lap_progress: float = 0.0
    rewound_this_lap: bool = False


@dataclass
class ReferenceLap:
    track_ordinal: int
    car_ordinal: int
    car_pi: int
    lap_time_s: float
    lap_length_m: float
    step_m: float
    times_s: list[float]
    speeds_kmh: list[float]


def _key(track_ordinal: int, car_ordinal: int, car_pi: int) -> str:
    return f"{int(track_ordinal)}:{int(car_ordinal)}:{int(car_pi)}"


def _build_reference(
    track_ordinal: int,
    car_ordinal: int,
    car_pi: int,
    lap_time_s: float,
    samples: list[tuple[float, float, float]],
    step_m: float = STEP_M,
) -> ReferenceLap | None:
    if len(samples) < 20 or lap_time_s <= 10.0:
        return None
    dists = np.array([p[0] for p in samples], dtype=float)
    times = np.array([p[1] for p in samples], dtype=float)
    speeds = np.array([p[2] for p in samples], dtype=float)
    order = np.argsort(dists, kind="stable")
    dists, times, speeds = dists[order], times[order], speeds[order]
    keep = np.concatenate(([True], np.diff(dists) > 0.25))
    dists, times, speeds = dists[keep], times[keep], speeds[keep]
    if len(dists) < 20 or dists[-1] < 500.0:
        return None
    lap_len = float(dists[-1])
    grid = np.arange(0.0, lap_len, step_m, dtype=float)
    if grid[-1] < lap_len:
        grid = np.append(grid, lap_len)
    times = np.maximum.accumulate(times)
    grid_t = np.interp(grid, dists, times)
    grid_s = np.interp(grid, dists, speeds)
    if grid_t[-1] > 0:
        scale = lap_time_s / float(grid_t[-1])
        if 0.85 <= scale <= 1.15:
            grid_t *= scale
    return ReferenceLap(
        track_ordinal=int(track_ordinal),
        car_ordinal=int(car_ordinal),
        car_pi=int(car_pi),
        lap_time_s=round(float(lap_time_s), 4),
        lap_length_m=round(lap_len, 2),
        step_m=float(step_m),
        times_s=[round(float(v), 3) for v in grid_t],
        speeds_kmh=[round(float(v), 1) for v in grid_s],
    )


class DeltaTracker:
    """Tracks live lap delta against the fastest clean lap for each car+track+PI."""

    def __init__(self, cache_path: Optional[Path] = None):
        self._cache_path = Path(cache_path) if cache_path is not None else paths.LAP_REF_CACHE
        self._refs: dict[str, ReferenceLap] = {}
        self._dirty = False
        self._load()
        self.reset_lap()

    def _load(self) -> None:
        if not self._cache_path.exists():
            return
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Could not load lap reference cache: %s", exc)
            return
        if not isinstance(raw, dict):
            return
        for key, item in raw.items():
            if not isinstance(item, dict):
                continue
            try:
                times = [float(v) for v in item["times_s"]]
                speeds = [float(v) for v in item["speeds_kmh"]]
                if len(times) < 2 or len(times) != len(speeds):
                    continue
                self._refs[str(key)] = ReferenceLap(
                    track_ordinal=int(item["track_ordinal"]),
                    car_ordinal=int(item["car_ordinal"]),
                    car_pi=int(item["car_pi"]),
                    lap_time_s=float(item["lap_time_s"]),
                    lap_length_m=float(item["lap_length_m"]),
                    step_m=float(item.get("step_m", STEP_M)),
                    times_s=times,
                    speeds_kmh=speeds,
                )
            except (KeyError, TypeError, ValueError):
                continue

    def save(self) -> None:
        if not self._dirty:
            return
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache_path.with_suffix(self._cache_path.suffix + ".tmp")
            payload = {k: asdict(v) for k, v in self._refs.items()}
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            tmp.replace(self._cache_path)
            self._dirty = False
        except OSError as exc:
            log.warning("Could not save lap reference cache: %s", exc)

    def reset_lap(self) -> None:
        self._active_key: str = ""
        self._prev_lap: int = -1
        self._prev_ct: float = -1.0
        self._prev_dist: float = 0.0
        self._lap_start_dist: float = 0.0
        self._lap_samples: list[tuple[float, float, float]] = []
        self._frame_count: int = 0
        self._rewound: bool = False
        self._delta_hist: deque[tuple[float, float]] = deque(maxlen=60)

    def get_reference(self, track_ordinal: int, car_ordinal: int, car_pi: int) -> ReferenceLap | None:
        return self._refs.get(_key(track_ordinal, car_ordinal, car_pi))

    def _store_if_faster(self, key: str, ref: ReferenceLap, persist: bool) -> bool:
        cur = self._refs.get(key)
        if cur is not None and ref.lap_time_s >= cur.lap_time_s:
            return False
        self._refs[key] = ref
        self._dirty = True
        if persist:
            self.save()
        return True

    def _sample_ref_time(self, ref: ReferenceLap, lap_dist: float) -> float:
        max_idx = len(ref.times_s) - 1
        if max_idx <= 0 or ref.step_m <= 0:
            return 0.0
        pos = max(0.0, min(ref.lap_length_m, lap_dist))
        idx_f = pos / ref.step_m
        i0 = min(max_idx, int(idx_f))
        if i0 >= max_idx:
            return ref.times_s[-1]
        frac = min(1.0, max(0.0, idx_f - i0))
        return ref.times_s[i0] + frac * (ref.times_s[i0 + 1] - ref.times_s[i0])

    def update(self, frame: TelemetryFrame, allow_save: bool = True) -> DeltaState:
        if not frame.is_race_on or frame.track_ordinal <= 0 or frame.car_ordinal <= 0:
            self.reset_lap()
            return DeltaState()

        key = _key(frame.track_ordinal, frame.car_ordinal, frame.car_performance_index)
        if key != self._active_key:
            self.reset_lap()
            self._active_key = key
            self._lap_start_dist = frame.distance_traveled
            self._prev_lap = frame.lap_number
            self._prev_ct = frame.current_lap_time
            self._prev_dist = frame.distance_traveled

        ct = frame.current_lap_time
        ln = frame.lap_number
        dist = frame.distance_traveled

        # Standing-start countdown / fresh restart on Lap 0
        if ln == 0 and ct <= 0.02:
            if self._prev_ct > 1.0 or not self._lap_samples:
                self._lap_samples.clear()
                self._frame_count = 0
                self._rewound = False
                self._delta_hist.clear()
            self._lap_start_dist = dist
            self._prev_lap = ln
            self._prev_ct = ct
            self._prev_dist = dist
            ref = self._refs.get(key)
            return DeltaState(
                has_ref=ref is not None,
                ref_lap_time_s=ref.lap_time_s if ref else 0.0,
            )

        # Lap rollover
        if ln > self._prev_lap:
            lap_span = (self._lap_samples[-1][0] - self._lap_samples[0][0]) if self._lap_samples else 0.0
            if (
                ln == self._prev_lap + 1
                and not self._rewound
                and self._frame_count >= 120
                and lap_span >= 500.0
            ):
                lap_time = frame.last_lap_time if 10.0 < frame.last_lap_time < 1200.0 else self._prev_ct
                ref_new = _build_reference(
                    frame.track_ordinal,
                    frame.car_ordinal,
                    frame.car_performance_index,
                    lap_time,
                    self._lap_samples,
                )
                if ref_new is not None:
                    self._store_if_faster(key, ref_new, persist=allow_save)
            self._lap_samples.clear()
            self._frame_count = 0
            self._rewound = False
            self._delta_hist.clear()
            self._lap_start_dist = dist
        elif ln == self._prev_lap and ct < self._prev_ct - 0.5:
            # In-lap rewind detected
            if ct > 0.5:
                self._rewound = True
                self._lap_samples = [p for p in self._lap_samples if p[1] <= ct]
                self._delta_hist.clear()
            else:
                self._lap_samples.clear()
                self._frame_count = 0
                self._rewound = False
                self._delta_hist.clear()
                self._lap_start_dist = dist
        elif ln < self._prev_lap:
            self._lap_samples.clear()
            self._frame_count = 0
            self._rewound = False
            self._delta_hist.clear()
            self._lap_start_dist = dist

        lap_dist = max(0.0, dist - self._lap_start_dist)
        self._frame_count += 1
        if not self._lap_samples or lap_dist - self._lap_samples[-1][0] >= 2.0:
            self._lap_samples.append((lap_dist, ct, frame.speed_kmh))

        self._prev_lap = ln
        self._prev_ct = ct
        self._prev_dist = dist

        ref = self._refs.get(key)
        if ref is None:
            return DeltaState(has_ref=False, rewound_this_lap=self._rewound)

        ref_t = self._sample_ref_time(ref, lap_dist)
        delta_s = ct - ref_t
        self._delta_hist.append((ct, delta_s))
        trend = 0.0
        target_t = ct - 0.5
        for old_t, old_d in self._delta_hist:
            if old_t >= target_t:
                trend = delta_s - old_d
                break
        progress = min(1.0, max(0.0, lap_dist / max(ref.lap_length_m, 1.0)))
        return DeltaState(
            has_ref=True,
            delta_s=delta_s,
            delta_trend=trend,
            ref_lap_time_s=ref.lap_time_s,
            lap_progress=progress,
            rewound_this_lap=self._rewound,
        )

    def seed_from_csv(self, csv_path: Path | str) -> bool:
        """Extract the fastest clean full lap from a 90-column CSV and store if faster."""
        path = Path(csv_path)
        if not path.is_file():
            return False

        laps: dict[int, list[tuple[float, float, float]]] = {}
        lap_meta: dict[int, tuple[int, int, int, float, bool, int]] = {}
        prev_ln = -1
        prev_ct = -1.0
        start_dist = 0.0
        rewound = False
        frame_counts: dict[int, int] = {}

        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                f = csv_row_to_frame(row)
                if not f.is_race_on or f.track_ordinal <= 0 or f.car_ordinal <= 0:
                    continue
                ln = f.lap_number
                ct = f.current_lap_time
                if ln != prev_ln:
                    if prev_ln >= 0 and prev_ln in lap_meta:
                        tr, ca, pi, max_ct, rw, _ = lap_meta[prev_ln]
                        best_t = f.last_lap_time if (ln == prev_ln + 1 and 10.0 < f.last_lap_time < 1200.0) else max_ct
                        lap_meta[prev_ln] = (tr, ca, pi, best_t, rw, frame_counts.get(prev_ln, 0))
                    start_dist = f.distance_traveled
                    rewound = False
                    laps.setdefault(ln, [])
                elif ct < prev_ct - 0.5:
                    if ct > 0.5:
                        rewound = True
                        laps[ln] = [p for p in laps.get(ln, []) if p[1] <= ct]
                    else:
                        start_dist = f.distance_traveled
                        laps[ln] = []
                        rewound = False
                elif ln == 0 and ct <= 0.02:
                    start_dist = f.distance_traveled
                    laps[ln] = []

                d = max(0.0, f.distance_traveled - start_dist)
                buf = laps.setdefault(ln, [])
                if not buf or d - buf[-1][0] >= 2.0:
                    buf.append((d, ct, f.speed_kmh))
                frame_counts[ln] = frame_counts.get(ln, 0) + 1
                cur_max_ct = max(ct, lap_meta[ln][3]) if ln in lap_meta else ct
                lap_meta[ln] = (f.track_ordinal, f.car_ordinal, f.car_performance_index, cur_max_ct, rewound, frame_counts[ln])
                prev_ln = ln
                prev_ct = ct

        candidates: list[tuple[bool, float, int]] = []
        for ln, buf in laps.items():
            meta = lap_meta.get(ln)
            if not meta or len(buf) < 40:
                continue
            tr, ca, pi, lap_time, rw, fcount = meta
            span = buf[-1][0] - buf[0][0]
            if rw or fcount < 120 or span < 500.0 or lap_time < 20.0:
                continue
            candidates.append((ln >= 1, lap_time, ln))

        if not candidates:
            return False
        # Prefer flying clean laps (ln >= 1) when available
        flying = [c for c in candidates if c[0]]
        pool = flying if flying else candidates
        _, best_time, best_ln = min(pool, key=lambda c: c[1])
        tr, ca, pi, _, _, _ = lap_meta[best_ln]
        ref = _build_reference(tr, ca, pi, best_time, laps[best_ln])
        if ref is None:
            return False
        return self._store_if_faster(_key(tr, ca, pi), ref, persist=True)
