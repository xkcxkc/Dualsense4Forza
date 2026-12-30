"""按车型和性能指数学习全油门功率曲线与升挡点。"""
from __future__ import annotations

import csv
import json
import math
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from time import monotonic

from modules.config import paths
from modules.config.settings import Settings
from modules.telemetry.packet import TelemetryFrame, csv_row_to_frame


@dataclass
class ShiftCueEvent:
    triggered: bool
    gear: int
    rpm: float
    optimal_rpm: float
    redline_rpm: float
    confidence: float
    lead_rpm: float


@dataclass
class CarDynoSnapshot:
    car_ordinal: int
    car_pi: int
    rpm_bins: list[float]
    power_kw: list[float]
    observed_max_rpm: float
    peak_power_rpm: float
    peak_power_kw: float
    gear_shift_rpms: dict[int, float]
    learned_confidence: float
    samples: int


def _driven_slip(f: TelemetryFrame) -> float:
    front = max(abs(f.tire_slip_ratio_fl), abs(f.tire_slip_ratio_fr))
    rear = max(abs(f.tire_slip_ratio_rl), abs(f.tire_slip_ratio_rr))
    return front if f.drive_train == 0 else rear if f.drive_train == 1 else max(front, rear)


def _record(store: dict[int, list[float]], key: int, value: float):
    bucket = store.setdefault(key, [])
    bucket.append(value)
    del bucket[:-60]


def _power(xs, ys, rpm):
    i = bisect_left(xs, rpm)
    if not i:
        return ys[0]
    if i == len(xs):
        return ys[-1]
    return ys[i-1] + (ys[i] - ys[i-1]) * (rpm - xs[i-1]) / (xs[i] - xs[i-1])


def _solve(xs, ys, peak, ceiling, rho):
    if not 0.55 < rho < 0.96 or len(xs) < 4:
        return ceiling
    # 两条分段线性曲线的折点并集覆盖所有可能的首次交点。
    start = max(peak, xs[0] / rho)
    end = min(ceiling, xs[-1])
    if start > end:
        return ceiling
    prev = start
    gap = _power(xs, ys, start) - _power(xs, ys, start * rho)
    if gap <= 0:
        return start
    for rpm in sorted({*xs, *(x / rho for x in xs), end}):
        if start < rpm <= end:
            diff = _power(xs, ys, rpm) - _power(xs, ys, rpm * rho)
            if diff <= 0:
                return prev + (rpm - prev) * gap / (gap - diff)
            prev, gap = rpm, diff
    return ceiling


@dataclass
class _Profile:
    reported: float = 0.0
    observed: float = 0.0
    top: int = 0
    samples: int = 0
    bins: dict[int, list[float]] = field(default_factory=dict)
    ratios: dict[int, list[float]] = field(default_factory=dict)
    cached: CarDynoSnapshot | None = None

    def learn(self, f: TelemetryFrame) -> bool:
        if not f.is_race_on or not 1 <= f.gear <= 10 or not 0 < f.rpm < 100000:
            return False
        changed = False
        if 0 < f.max_rpm < 100000 and f.max_rpm != self.reported:
            self.reported = f.max_rpm
            self.cached = None
            changed = True
        if f.gear > self.top:
            self.top = f.gear
            changed = True
        slip = _driven_slip(f)
        if not f.clutch and 5 < f.speed_ms < 1000:
            if slip < 0.25 and f.speed_ms > 8:
                _record(self.ratios, f.gear, f.rpm / f.speed_ms)
                changed = True
            if f.accel >= 245 and f.power > 500 and f.brake < 10 and slip < 0.25:
                if f.rpm > self.observed:
                    self.observed = f.rpm
                    changed = True
            if f.accel >= 245 and 500 < f.power < math.inf and f.brake < 10 and slip < 0.35:
                _record(self.bins, round(f.rpm / 100) * 100, f.power / 1000)
                self.samples += 1
                changed = True
        return changed

    def ceiling(self):
        xs = sorted(k for k, v in self.bins.items() if len(v) >= 3)
        if self.samples >= 60 and len(xs) >= 8:
            # 用稳定全油门功率分箱最高转速抑制单帧超转毛刺污染。
            true_redline = min(xs[-1] + 50.0, self.observed if self.observed > 0 else math.inf)
            limit = self.reported * 0.975 if self.reported else math.inf
            return min(true_redline * 0.975, limit)
        return self.reported * 0.93

    def snapshot(self, ordinal, pi):
        xs = sorted(k for k, v in self.bins.items() if len(v) >= 3)
        raw = [median(self.bins[k]) for k in xs]
        ys = raw.copy()
        for i in range(1, len(xs) - 1):
            if xs[i+1] - xs[i-1] == 200:
                ys[i] = (raw[i-1] + 2 * raw[i] + raw[i+1]) / 4
        peak = xs[ys.index(max(ys))] if xs else 0
        span = xs[-1] - xs[0] if xs else 0
        confidence = min(1.0, self.samples / 300, len(xs) / 20, span / 2500)
        ratios = {g: median(v) for g, v in self.ratios.items() if len(v) >= 3}
        points = {}
        for gear in range(1, self.top):
            rho = ratios[gear+1] / ratios[gear] if gear in ratios and gear+1 in ratios else 0
            points[gear] = _solve(xs, ys, peak, self.ceiling(), rho)
        return CarDynoSnapshot(ordinal, pi, xs, ys, self.observed, peak,
                               max(ys, default=0.0), points, confidence, self.samples)


def _buckets(data, limit):
    result = {}
    for key, values in data.items():
        if not (0 <= int(key) <= limit and isinstance(values, list) and 0 < len(values) <= 60):
            raise ValueError
        if not all(0 < float(v) < 1e12 for v in values):
            raise ValueError
        result[int(key)] = list(map(float, values))
    return result


class ShiftAdvisor:
    def __init__(self, cache_path: Path | None = None):
        self.cache_path = Path(cache_path) if cache_path is not None else paths.CAR_DYNO_CACHE
        self._cars: dict[str, _Profile] = {}
        self._dirty = False
        self._saved = monotonic()
        self._last = None
        self._rate = 0.0
        self._latched = False
        self.load()

    def load(self):
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            cars = {}
            for key, d in data.items():
                ordinal, pi = map(int, key.split(":"))
                p = _Profile(float(d["reported"]), float(d["observed"]), int(d["top"]),
                             int(d["samples"]), _buckets(d["bins"], 100000),
                             _buckets(d["ratios"], 10))
                if not (0 <= p.reported < 100000 and 0 <= p.observed < 100000
                        and 0 <= p.top <= 10 and p.samples >= 0):
                    raise ValueError
                cars[f"{ordinal}:{pi}"] = p
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            return
        self._cars = cars
        self._dirty = False
        self._last = None

    def save(self):
        self._saved = monotonic()
        if not self._dirty:
            return
        tmp = self.cache_path.with_suffix(".json.tmp")
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            data = {key: {k: v for k, v in vars(p).items() if k != "cached"}
                    for key, p in self._cars.items()}
            tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
            tmp.replace(self.cache_path)
        except (OSError, ValueError):
            return
        self._dirty = False

    def seed_from_csv(self, csv_path: Path | str) -> int:
        updated = set()
        with Path(csv_path).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                f = csv_row_to_frame(row)
                if not f.is_race_on or f.gear < 1:
                    continue
                key = f"{f.car_ordinal}:{f.car_performance_index}"
                p = self._cars.get(key)
                if p is None:
                    p = self._cars[key] = _Profile()
                if p.learn(f):
                    updated.add(key)
                    p.cached = None
                    self._dirty = True
        self.save()
        return len(updated)

    def get_snapshot(self, car_ordinal: int, car_pi: int) -> CarDynoSnapshot:
        return self._cars.get(f"{car_ordinal}:{car_pi}", _Profile()).snapshot(car_ordinal, car_pi)

    def update(self, frame: TelemetryFrame, s: Settings, dt_s: float) -> ShiftCueEvent | None:
        f = frame
        if not f.is_race_on:
            self._last = None
            return None
        if f.gear > 10:
            # FM8 换挡过渡帧会将 Gear 置为 11，跳过以免重置状态。
            return None
        key = f"{f.car_ordinal}:{f.car_performance_index}"
        p = self._cars.get(key)
        if p is None:
            p = self._cars[key] = _Profile()
        if p.learn(f):
            self._dirty = True
        if self._dirty and monotonic() - self._saved >= 30:
            self.save()
        changed = self._last is None or self._last[:2] != (key, f.gear)
        previous_rpm = f.rpm if changed else self._last[2]
        if changed:
            self._rate = 0.0
            self._latched = False
        elif dt_s > 0:
            rate = max(0.0, min(6000.0, (f.rpm - previous_rpm) / dt_s))
            self._rate += (rate - self._rate) * (1 - math.exp(-dt_s / 0.06))
        self._last = key, f.gear, f.rpm
        if not 1 <= f.gear < p.top:
            return None
        # 限制实时求解频率，避免每帧重算所有分箱的中位数。
        if changed or p.cached is None or p.samples - p.cached.samples >= 12:
            p.cached = p.snapshot(f.car_ordinal, f.car_performance_index)
        snap = p.cached
        optimal = snap.gear_shift_rpms[f.gear]
        if f.rpm < optimal * 0.90 <= previous_rpm:
            self._latched = False
            self._rate = 0.0
        lead = f.rpm + self._rate * s.shift_lead_ms / 1000
        min_rpm_ok = f.rpm >= optimal * 0.88 and (
            snap.peak_power_rpm <= 0 or f.rpm >= snap.peak_power_rpm * 0.90
        )
        if (s.enable_shift_cue and not self._latched and f.accel >= 200 and not f.clutch
                and f.gear >= s.shift_min_gear and min_rpm_ok and 0 < optimal <= lead):
            self._latched = True
            return ShiftCueEvent(True, f.gear, f.rpm, optimal, p.ceiling(), snap.learned_confidence, lead)
        return None
