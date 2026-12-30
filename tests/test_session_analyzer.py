"""Tests for post-race session analyzer (synthetic + real Hockenheim CSV)."""
from __future__ import annotations

import csv
import math
from pathlib import Path

from modules.telemetry import CSV_COLUMNS, TelemetryFrame, analyze_session, frame_to_csv_row


def _write_synthetic_session(path: Path) -> None:
    rows = []
    # 2 clean flying laps (Lap 1 & Lap 2) + Lap 3 with a rewind, 2-corner oval/chicane
    total_len = 2400.0
    dt = 1.0 / 60.0

    def emit_lap(ln: int, c1_factor: float, c2_factor: float, do_rewind: bool = False):
        dist0 = ln * total_len
        n = 1800  # 30s base lap
        t = 0.0
        for i in range(n):
            frac = i / n
            d = frac * total_len
            angle = frac * 2.0 * math.pi
            x = math.cos(angle) * 380.0
            z = math.sin(angle) * 380.0
            # Two braking corners at ~25% and ~70%
            c1 = math.exp(-((frac - 0.25) / 0.055) ** 2)
            c2 = math.exp(-((frac - 0.70) / 0.055) ** 2)
            spd_kmh = 210.0 - 110.0 * c1 * c1_factor - 120.0 * c2 * c2_factor
            spd_ms = max(15.0, spd_kmh / 3.6)
            brk = 200 if (0.19 < frac < 0.24 or 0.64 < frac < 0.69) else 0
            acc = 0 if brk > 0 else 255
            st = 100 if (0.22 < frac < 0.28) else (-100 if (0.67 < frac < 0.73) else 0)
            fsr = -1.8 if (ln == 2 and 0.65 < frac < 0.68) else (-0.4 if brk else 0.0)
            rsa = 2.0 if (ln == 2 and 0.71 < frac < 0.73) else 0.2
            temp = 240.0 if (ln == 2 and 0.68 < frac < 0.75) else 205.0
            srm = 2.5 if (ln == 2 and 0.26 < frac < 0.28) else 0.0
            t += dt * (1.0 + 0.15 * c1 * (1.0 - c1_factor) + 0.20 * c2 * (1.0 - c2_factor))
            f = TelemetryFrame(
                is_race_on=True, timestamp_ms=int((ln * 40 + t) * 1000),
                track_ordinal=999, car_ordinal=3919, car_performance_index=838,
                lap_number=ln, current_lap_time=t, distance_traveled=dist0 + d,
                position_x=x, position_z=z, speed_ms=spd_ms,
                gear=3 if spd_kmh < 140 else 4, brake=brk, accel=acc, steer=st,
                tire_slip_ratio_fl=fsr, tire_slip_angle_rl=rsa,
                tire_temp_rl=temp, surface_rumble_fl=srm,
                last_lap_time=30.0 if ln > 1 else 0.0,
            )
            rows.append(frame_to_csv_row(f))
            if do_rewind and i == 1300:
                # Rewind back to i=1150 (ct drops > 1s)
                t_rw = t - 2.5
                f_rw = TelemetryFrame(
                    is_race_on=True, timestamp_ms=int((ln * 40 + t) * 1000),
                    track_ordinal=999, car_ordinal=3919, car_performance_index=838,
                    lap_number=ln, current_lap_time=t_rw, distance_traveled=dist0 + d - 90.0,
                    position_x=x, position_z=z, speed_ms=30.0,
                )
                rows.append(frame_to_csv_row(f_rw))

    # Lap 1 fast in C1, slightly slower in C2; Lap 2 slower in C1, faster in C2 -> theoretical best beats both!
    emit_lap(1, c1_factor=0.70, c2_factor=0.95)
    emit_lap(2, c1_factor=0.98, c2_factor=0.72, do_rewind=True)

    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        writer.writerows(rows)


def test_session_analyzer_synthetic(tmp_path):
    csv_path = tmp_path / "syn.csv"
    _write_synthetic_session(csv_path)
    rep = analyze_session(csv_path)

    assert rep.car_ordinal == 3919 and rep.track_ordinal == 999
    assert len(rep.corners) >= 2
    assert len(rep.track_xy) > 50
    assert rep.total_rewinds == 1
    assert any(m.kind == "rewind" for m in rep.mistakes)
    assert any(m.kind == "lockup" for m in rep.mistakes)
    assert any(m.kind == "oversteer" for m in rep.mistakes)
    assert any(m.kind == "overheat" for m in rep.mistakes)
    assert any(m.kind == "offtrack" for m in rep.mistakes)
    assert rep.theoretical_best_s <= rep.best_lap_time_s
    assert len(rep.insights) >= 2
    # Dual-lap corner traces are uniformly resampled to 73 points (-180..+180m)
    sample_m = next(iter(rep.corner_metrics.values()))
    assert len(sample_m.trace.rel_dist_m) == 73
    assert len(sample_m.trace.speed_kmh) == 73


def test_session_analyzer_real_hockenheim():
    csv_path = Path("data/recordings/Forza_Telemetry_20261230_215822.csv")
    if not csv_path.is_file():
        return
    rep = analyze_session(csv_path)
    assert rep.car_ordinal == 3919 and rep.track_ordinal == 251
    assert 90.0 <= rep.best_lap_time_s <= 93.0
    assert rep.theoretical_best_s <= rep.best_lap_time_s
    assert rep.total_rewinds == 4
    assert len(rep.corners) >= 6
    assert len(rep.track_xy) > 100
    assert len(rep.insights) >= 3
