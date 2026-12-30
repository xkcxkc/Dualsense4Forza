"""Post-race session analyzer: theoretical best, 2D mistakes, corner compare, and insights."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .packet import TelemetryFrame, csv_row_to_frame

OVERHEAT_TEMP_F = 230.0
TRACE_REL_GRID = np.arange(-180.0, 181.0, 5.0, dtype=float)  # 73 points


@dataclass(slots=True)
class MistakePoint:
    x: float
    z: float
    kind: str  # "lockup" | "oversteer" | "overheat" | "rewind" | "offtrack"
    lap_num: int
    lap_time_s: float
    severity: float
    detail: str


@dataclass(slots=True)
class CornerDef:
    index: int
    name: str
    dist_m: float
    pct: float
    x: float
    z: float
    direction: str  # "LEFT" | "RIGHT"
    entry_spd: float
    apex_spd: float
    gear: int


@dataclass(slots=True)
class CornerTrace:
    rel_dist_m: list[float]
    speed_kmh: list[float]
    brake_pct: list[float]
    accel_pct: list[float]
    steer_pct: list[float]
    rear_temp_f: list[float]


@dataclass(slots=True)
class CornerLapMetrics:
    lap_num: int
    corner_idx: int
    sector_time_s: float
    delta_to_best_s: float
    entry_spd: float
    apex_spd: float
    exit_spd: float
    brake_start_rel_m: float | None
    peak_brake_pct: float
    front_lock_frames: int
    rear_spin_frames: int
    oversteer_frames: int
    offtrack_frames: int
    overlap_frames: int
    max_rear_temp_f: float
    trace: CornerTrace


@dataclass(slots=True)
class LapSummary:
    lap_num: int
    lap_time_s: float
    avg_spd: float
    max_spd: float
    wear_end_pct: float
    max_temp_f: float
    front_lock_pct: float
    rear_spin_pct: float
    oversteer_pct: float
    offtrack_pct: float
    brake_jitter_pct: float
    rewind_count: int
    is_clean_full: bool


@dataclass
class SessionReport:
    csv_path: str
    car_ordinal: int = 0
    car_pi: int = 0
    track_ordinal: int = 0
    lap_length_m: float = 0.0
    laps: list[LapSummary] = field(default_factory=list)
    best_lap_num: int | None = None
    best_lap_time_s: float = 0.0
    theoretical_best_s: float = 0.0
    potential_gain_s: float = 0.0
    total_rewinds: int = 0
    avg_brake_jitter_pct: float = 0.0
    peak_tire_temp_f: float = 0.0
    track_xy: list[tuple[float, float]] = field(default_factory=list)
    corners: list[CornerDef] = field(default_factory=list)
    corner_metrics: dict[tuple[int, int], CornerLapMetrics] = field(default_factory=dict)
    mistakes: list[MistakePoint] = field(default_factory=list)
    insights: list[str] = field(default_factory=list)


def _brake_jitter_pct(frames: list[TelemetryFrame]) -> float:
    if len(frames) < 4:
        return 0.0
    bk = np.array([f.brake for f in frames], dtype=float)
    db = np.diff(bk)
    mask = (bk[:-1] > 20) & (bk[1:] > 20)
    active = int(mask.sum())
    if active < 10:
        return 0.0
    signs = np.sign(db)
    rev = 0
    for i in range(1, len(signs)):
        if mask[i] and mask[i - 1] and signs[i] != 0 and signs[i - 1] != 0 and signs[i] != signs[i - 1] and abs(db[i]) >= 4:
            rev += 1
    return rev / active * 100.0


def _dedupe_mistakes(points: list[MistakePoint], min_dist_m: float = 45.0) -> list[MistakePoint]:
    out: list[MistakePoint] = []
    # Rewinds are always kept individually if separated > 15m; others dedupe per (lap, kind)
    for pt in sorted(points, key=lambda p: p.severity, reverse=True):
        thresh = 15.0 if pt.kind == "rewind" else min_dist_m
        dup = False
        for existing in out:
            if existing.lap_num == pt.lap_num and existing.kind == pt.kind:
                dx = pt.x - existing.x
                dz = pt.z - existing.z
                if dx * dx + dz * dz < thresh * thresh:
                    dup = True
                    break
        if not dup:
            out.append(pt)
    return sorted(out, key=lambda p: (p.lap_num, p.lap_time_s))


def _detect_corners(frames: list[TelemetryFrame], dists: np.ndarray, lap_len: float) -> list[CornerDef]:
    if len(frames) < 60 or lap_len < 400.0:
        return []
    spd = np.array([f.speed_kmh for f in frames], dtype=float)
    max_spd = float(np.max(spd))
    if max_spd < 40.0:
        return []
    kernel = np.ones(15, dtype=float) / 15.0
    sm_spd = np.convolve(spd, kernel, mode="same")
    cap_spd = min(195.0, max_spd * 0.85)
    win = 90
    indices: list[int] = []
    for i in range(win, len(sm_spd) - win):
        if dists[i] < 100.0 or dists[i] > lap_len - 100.0:
            continue
        if sm_spd[i] < cap_spd and sm_spd[i] == float(np.min(sm_spd[i - win:i + win])):
            if not indices or (dists[i] - dists[indices[-1]]) >= 140.0:
                indices.append(i)
    corners: list[CornerDef] = []
    for ci, idx in enumerate(indices, 1):
        i0 = max(0, idx - 180)
        entry_spd = float(np.max(spd[i0:idx + 1]))
        st_slice = [frames[k].steer for k in range(max(0, idx - 30), min(len(frames), idx + 30))]
        st_avg = float(np.mean(st_slice)) if st_slice else 0.0
        direction = "RIGHT" if st_avg >= 0 else "LEFT"
        f = frames[idx]
        corners.append(CornerDef(
            index=ci,
            name=f"C{ci}",
            dist_m=float(dists[idx]),
            pct=float(dists[idx] / max(lap_len, 1.0) * 100.0),
            x=f.position_x,
            z=f.position_z,
            direction=direction,
            entry_spd=entry_spd,
            apex_spd=float(spd[idx]),
            gear=f.gear,
        ))
    return corners


def _nearest_corner_name(x: float, z: float, corners: list[CornerDef]) -> str:
    if not corners:
        return "未知弯"
    best = min(corners, key=lambda c: (c.x - x) ** 2 + (c.z - z) ** 2)
    return best.name


def _empty_trace() -> CornerTrace:
    zeros = [0.0] * len(TRACE_REL_GRID)
    return CornerTrace(
        rel_dist_m=[float(v) for v in TRACE_REL_GRID],
        speed_kmh=zeros[:],
        brake_pct=zeros[:],
        accel_pct=zeros[:],
        steer_pct=zeros[:],
        rear_temp_f=zeros[:],
    )


def analyze_session(csv_path: Path | str) -> SessionReport:
    path = Path(csv_path)
    report = SessionReport(csv_path=str(path))
    if not path.is_file():
        return report

    all_frames_by_lap: dict[int, list[TelemetryFrame]] = {}
    final_frames_by_lap: dict[int, list[TelemetryFrame]] = {}
    rewinds_by_lap: dict[int, list[MistakePoint]] = {}
    lap_reported_time: dict[int, float] = {}
    prev_ln = -1
    prev_ct = -1.0
    prev_frame: TelemetryFrame | None = None

    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            f = csv_row_to_frame(row)
            if not f.is_race_on:
                continue
            if not report.car_ordinal and f.car_ordinal > 0:
                report.car_ordinal = f.car_ordinal
                report.car_pi = f.car_performance_index
                report.track_ordinal = f.track_ordinal

            ln = f.lap_number
            ct = f.current_lap_time
            if ln != prev_ln:
                if prev_ln >= 0 and ln == prev_ln + 1 and 10.0 < f.last_lap_time < 1200.0:
                    lap_reported_time[prev_ln] = f.last_lap_time
                all_frames_by_lap.setdefault(ln, [])
                final_frames_by_lap.setdefault(ln, [])
            elif prev_frame is not None and ct < prev_ct - 0.5:
                if ct > 0.5:
                    # Genuine mid-lap rewind
                    rewinds_by_lap.setdefault(ln, []).append(MistakePoint(
                        x=prev_frame.position_x,
                        z=prev_frame.position_z,
                        kind="rewind",
                        lap_num=ln,
                        lap_time_s=prev_ct,
                        severity=10.0,
                        detail=f"倒带 ({prev_ct:.1f}s → {ct:.1f}s)",
                    ))
                    final_frames_by_lap[ln] = [
                        fr for fr in final_frames_by_lap[ln] if fr.current_lap_time <= ct
                    ]
                else:
                    # Standing-start reset on Lap 0
                    all_frames_by_lap[ln] = []
                    final_frames_by_lap[ln] = []

            all_frames_by_lap.setdefault(ln, []).append(f)
            final_frames_by_lap.setdefault(ln, []).append(f)
            prev_ln = ln
            prev_ct = ct
            prev_frame = f

    if not final_frames_by_lap:
        return report

    # Build lap summaries and collect raw mistakes
    raw_mistakes: list[MistakePoint] = []
    lap_dists: dict[int, np.ndarray] = {}
    jitter_vals: list[float] = []
    peak_temp = 0.0

    for ln in sorted(final_frames_by_lap):
        raw_list = all_frames_by_lap.get(ln, [])
        fin_list = final_frames_by_lap[ln]
        if len(fin_list) < 60:
            continue

        d_arr = np.array([f.distance_traveled for f in fin_list], dtype=float)
        d0 = d_arr[0]
        # Skip pre-green countdown frames if Lap 0 starts negative
        if ln == 0:
            green = [i for i, f in enumerate(fin_list) if f.current_lap_time > 0.02]
            if green:
                d0 = float(d_arr[green[0]])
        rel_d = np.maximum(0.0, d_arr - d0)
        lap_dists[ln] = rel_d
        lap_span = float(rel_d[-1] - rel_d[0])

        max_ct = max(f.current_lap_time for f in fin_list)
        lap_time = lap_reported_time.get(ln, max_ct)
        rw_list = rewinds_by_lap.get(ln, [])
        raw_mistakes.extend(rw_list)
        rw_count = len(rw_list)
        is_clean_full = (rw_count == 0 and lap_span >= 1000.0 and lap_time >= 20.0)

        spd = np.array([f.speed_kmh for f in raw_list], dtype=float)
        brk = np.array([f.brake for f in raw_list], dtype=float)
        acc = np.array([f.accel for f in raw_list], dtype=float)
        fsr = np.array([min(f.tire_slip_ratio_fl, f.tire_slip_ratio_fr) for f in raw_list], dtype=float)
        rsr = np.array([max(f.tire_slip_ratio_rl, f.tire_slip_ratio_rr) for f in raw_list], dtype=float)
        rsa = np.array([max(abs(f.tire_slip_angle_rl), abs(f.tire_slip_angle_rr)) for f in raw_list], dtype=float)
        fsa = np.array([max(abs(f.tire_slip_angle_fl), abs(f.tire_slip_angle_fr)) for f in raw_list], dtype=float)
        srm = np.array([
            max(f.surface_rumble_fl, f.surface_rumble_fr, f.surface_rumble_rl, f.surface_rumble_rr)
            for f in raw_list
        ], dtype=float)
        t_max_arr = np.array([
            max(f.tire_temp_fl, f.tire_temp_fr, f.tire_temp_rl, f.tire_temp_rr) for f in raw_list
        ], dtype=float)
        t_rear_arr = np.array([max(f.tire_temp_rl, f.tire_temp_rr) for f in raw_list], dtype=float)

        lap_peak_temp = float(np.max(t_max_arr)) if len(t_max_arr) else 0.0
        peak_temp = max(peak_temp, lap_peak_temp)
        wear_end = max(fin_list[-1].tire_wear_fl, fin_list[-1].tire_wear_fr,
                       fin_list[-1].tire_wear_rl, fin_list[-1].tire_wear_rr) * 100.0
        jitter = _brake_jitter_pct(fin_list)
        if lap_span >= 1000.0:
            jitter_vals.append(jitter)

        flock_mask = (brk > 20) & (fsr < -1.0) & (spd > 30)
        rspin_mask = (acc > 40) & (rsr > 1.0) & (spd > 30)
        ovrst_mask = (rsa > 1.2) & (rsa > fsa + 0.35) & (spd > 30)
        off_mask = (srm > 1.5) & (spd > 20)

        for i in range(0, len(raw_list), 2):
            fr = raw_list[i]
            if flock_mask[i] and fsr[i] < -1.4:
                raw_mistakes.append(MistakePoint(
                    fr.position_x, fr.position_z, "lockup", ln, fr.current_lap_time,
                    float(abs(fsr[i])), f"前轮抱死 ({fsr[i]:.2f})"
                ))
            if (rsa[i] > 1.75 and spd[i] > 35):
                raw_mistakes.append(MistakePoint(
                    fr.position_x, fr.position_z, "oversteer", ln, fr.current_lap_time,
                    float(rsa[i]), f"甩尾角 {rsa[i]:.2f}"
                ))
            if t_rear_arr[i] > OVERHEAT_TEMP_F and spd[i] > 30:
                raw_mistakes.append(MistakePoint(
                    fr.position_x, fr.position_z, "overheat", ln, fr.current_lap_time,
                    float(t_rear_arr[i] - OVERHEAT_TEMP_F), f"后胎过热 {t_rear_arr[i]:.0f}°F"
                ))
            if off_mask[i] and srm[i] > 1.8:
                raw_mistakes.append(MistakePoint(
                    fr.position_x, fr.position_z, "offtrack", ln, fr.current_lap_time,
                    float(srm[i]), f"出界/路边草地"
                ))

        report.laps.append(LapSummary(
            lap_num=ln,
            lap_time_s=round(float(lap_time), 3),
            avg_spd=round(float(np.mean(spd)), 1),
            max_spd=round(float(np.max(spd)), 1),
            wear_end_pct=round(float(wear_end), 1),
            max_temp_f=round(lap_peak_temp, 1),
            front_lock_pct=round(float(np.mean(flock_mask) * 100.0), 2),
            rear_spin_pct=round(float(np.mean(rspin_mask) * 100.0), 2),
            oversteer_pct=round(float(np.mean(ovrst_mask) * 100.0), 2),
            offtrack_pct=round(float(np.mean(off_mask) * 100.0), 2),
            brake_jitter_pct=round(jitter, 2),
            rewind_count=rw_count,
            is_clean_full=is_clean_full,
        ))

    report.total_rewinds = sum(l.rewind_count for l in report.laps)
    report.avg_brake_jitter_pct = round(float(np.mean(jitter_vals)), 2) if jitter_vals else 0.0
    report.peak_tire_temp_f = round(peak_temp, 1)
    report.mistakes = _dedupe_mistakes(raw_mistakes)

    if not report.laps:
        return report

    # Select best reference lap (prefer clean flying lap ln >= 1)
    clean_laps = [l for l in report.laps if l.is_clean_full]
    flying_clean = [l for l in clean_laps if l.lap_num >= 1]
    if flying_clean:
        best_summary = min(flying_clean, key=lambda l: l.lap_time_s)
    elif clean_laps:
        best_summary = min(clean_laps, key=lambda l: l.lap_time_s)
    else:
        best_summary = max(report.laps, key=lambda l: len(final_frames_by_lap.get(l.lap_num, [])))

    best_ln = best_summary.lap_num
    report.best_lap_num = best_ln
    report.best_lap_time_s = best_summary.lap_time_s
    report.theoretical_best_s = best_summary.lap_time_s

    ref_frames = final_frames_by_lap[best_ln]
    ref_dists = lap_dists[best_ln]
    lap_len = float(ref_dists[-1])
    report.lap_length_m = round(lap_len, 1)

    # Track 2D outline (~350 points)
    step = max(1, len(ref_frames) // 350)
    report.track_xy = [(ref_frames[i].position_x, ref_frames[i].position_z) for i in range(0, len(ref_frames), step)]
    if report.track_xy and report.track_xy[-1] != (ref_frames[-1].position_x, ref_frames[-1].position_z):
        report.track_xy.append((ref_frames[-1].position_x, ref_frames[-1].position_z))

    # Corner detection + sector bounds
    corners = _detect_corners(ref_frames, ref_dists, lap_len)
    report.corners = corners
    if not corners:
        return report

    # Sector bounds: [s0, s1] around each corner using midpoints between corners
    bounds: list[tuple[float, float]] = []
    for i, c in enumerate(corners):
        lo = 0.0 if i == 0 else 0.5 * (corners[i - 1].dist_m + c.dist_m)
        hi = lap_len if i == len(corners) - 1 else 0.5 * (c.dist_m + corners[i + 1].dist_m)
        bounds.append((lo, hi))

    # Per-lap per-corner metrics & traces
    clean_sector_times: dict[int, list[float]] = {c.index: [] for c in corners}
    best_sector_times: dict[int, float] = {}

    for lap in report.laps:
        ln = lap.lap_num
        frames = final_frames_by_lap.get(ln)
        dists = lap_dists.get(ln)
        if not frames or dists is None or len(frames) < 60:
            continue
        ct_arr = np.array([f.current_lap_time for f in frames], dtype=float)
        spd_arr = np.array([f.speed_kmh for f in frames], dtype=float)
        brk_arr = np.array([f.brake / 2.55 for f in frames], dtype=float)
        acc_arr = np.array([f.accel / 2.55 for f in frames], dtype=float)
        str_arr = np.array([f.steer / 1.27 for f in frames], dtype=float)
        rtmp_arr = np.array([max(f.tire_temp_rl, f.tire_temp_rr) for f in frames], dtype=float)

        for ci, c in enumerate(corners):
            s_lo, s_hi = bounds[ci]
            if dists[-1] < s_lo + 40.0:
                continue
            t_lo = float(np.interp(s_lo, dists, ct_arr))
            t_hi = float(np.interp(min(s_hi, float(dists[-1])), dists, ct_arr))
            sec_t = max(0.0, t_hi - t_lo)
            if lap.is_clean_full and dists[-1] >= s_hi - 50.0 and sec_t > 0.5:
                clean_sector_times[c.index].append(sec_t)
            if ln == best_ln:
                best_sector_times[c.index] = sec_t

            w_lo, w_hi = c.dist_m - 180.0, c.dist_m + 180.0
            idx_mask = (dists >= w_lo) & (dists <= w_hi)
            w_idx = np.where(idx_mask)[0]
            if len(w_idx) < 10:
                continue
            w_rel = dists[w_idx] - c.dist_m
            w_spd = spd_arr[w_idx]
            w_brk = brk_arr[w_idx]
            w_acc = acc_arr[w_idx]
            w_str = str_arr[w_idx]
            w_tmp = rtmp_arr[w_idx]
            w_frames = [frames[k] for k in w_idx]

            # Resample onto uniform 73-pt grid (-180..+180m)
            order = np.argsort(w_rel, kind="stable")
            wr = w_rel[order]
            trace = CornerTrace(
                rel_dist_m=[float(v) for v in TRACE_REL_GRID],
                speed_kmh=[round(float(v), 1) for v in np.interp(TRACE_REL_GRID, wr, w_spd[order])],
                brake_pct=[round(float(v), 1) for v in np.interp(TRACE_REL_GRID, wr, w_brk[order])],
                accel_pct=[round(float(v), 1) for v in np.interp(TRACE_REL_GRID, wr, w_acc[order])],
                steer_pct=[round(float(v), 1) for v in np.interp(TRACE_REL_GRID, wr, w_str[order])],
                rear_temp_f=[round(float(v), 1) for v in np.interp(TRACE_REL_GRID, wr, w_tmp[order])],
            )

            brk_hits = np.where(w_brk > 15.0)[0]
            brk_start = float(w_rel[brk_hits[0]]) if len(brk_hits) else None
            flock_n = sum(1 for fr in w_frames if fr.brake > 15 and min(fr.tire_slip_ratio_fl, fr.tire_slip_ratio_fr) < -1.0)
            rspin_n = sum(1 for fr in w_frames if fr.accel > 30 and max(fr.tire_slip_ratio_rl, fr.tire_slip_ratio_rr) > 1.0)
            ovrst_n = sum(1 for fr in w_frames if max(abs(fr.tire_slip_angle_rl), abs(fr.tire_slip_angle_rr)) > 1.4)
            off_n = sum(1 for fr in w_frames if max(fr.surface_rumble_fl, fr.surface_rumble_fr, fr.surface_rumble_rl, fr.surface_rumble_rr) > 1.5)
            ovl_n = sum(1 for fr in w_frames if fr.brake > 20 and fr.accel > 20)

            report.corner_metrics[(ln, c.index)] = CornerLapMetrics(
                lap_num=ln,
                corner_idx=c.index,
                sector_time_s=round(sec_t, 3),
                delta_to_best_s=0.0,
                entry_spd=round(float(w_spd[0]), 1),
                apex_spd=round(float(np.min(w_spd)), 1),
                exit_spd=round(float(w_spd[-1]), 1),
                brake_start_rel_m=round(brk_start, 1) if brk_start is not None else None,
                peak_brake_pct=round(float(np.max(w_brk)), 1),
                front_lock_frames=flock_n,
                rear_spin_frames=rspin_n,
                oversteer_frames=ovrst_n,
                offtrack_frames=off_n,
                overlap_frames=ovl_n,
                max_rear_temp_f=round(float(np.max(w_tmp)), 1),
                trace=trace,
            )

    # Fill delta_to_best_s and theoretical best
    for (ln, cidx), m in report.corner_metrics.items():
        if cidx in best_sector_times:
            m.delta_to_best_s = round(m.sector_time_s - best_sector_times[cidx], 3)

    if len(clean_laps) >= 2 and all(clean_sector_times[c.index] for c in corners):
        tb = sum(min(clean_sector_times[c.index]) for c in corners)
        report.theoretical_best_s = round(float(min(tb, report.best_lap_time_s)), 3)
        report.potential_gain_s = round(max(0.0, report.best_lap_time_s - report.theoretical_best_s), 3)

    # Generate concise Chinese coaching insights
    insights: list[str] = []
    if report.potential_gain_s >= 0.15:
        insights.append(
            f"理论最优拼圈：{report.theoretical_best_s:.2f}s（比最快净圈 {report.best_lap_time_s:.2f}s 仍有 -{report.potential_gain_s:.2f}s 提升空间）。"
        )
    rw_pts = [m for m in report.mistakes if m.kind == "rewind"]
    if rw_pts:
        rw_counts: dict[str, int] = {}
        for pt in rw_pts:
            cname = _nearest_corner_name(pt.x, pt.z, corners)
            rw_counts[cname] = rw_counts.get(cname, 0) + 1
        top_rw, top_n = max(rw_counts.items(), key=lambda kv: kv[1])
        insights.append(
            f"倒带重灾区：{top_rw}（{top_n}/{len(rw_pts)} 次）— 建议直车身提前减速，避免弯中满舵补刹。"
        )
    worst_loss: tuple[float, CornerLapMetrics, CornerLapMetrics | None] | None = None
    for (ln, cidx), m in report.corner_metrics.items():
        if ln == best_ln or m.delta_to_best_s <= 0.25:
            continue
        ref_m = report.corner_metrics.get((best_ln, cidx))
        if worst_loss is None or m.delta_to_best_s > worst_loss[0]:
            worst_loss = (m.delta_to_best_s, m, ref_m)
    if worst_loss is not None:
        delta, m, ref_m = worst_loss
        detail = f"最大单弯丢时：Lap {m.lap_num} C{m.corner_idx} 慢了 +{delta:.2f}s"
        if ref_m is not None:
            if m.brake_start_rel_m is not None and ref_m.brake_start_rel_m is not None:
                shift = m.brake_start_rel_m - ref_m.brake_start_rel_m
                if abs(shift) >= 5.0:
                    detail += f"（刹车点{'晚' if shift > 0 else '早'} {abs(shift):.0f}m"
                    detail += f"，弯心 {m.apex_spd - ref_m.apex_spd:+.0f} km/h）"
                else:
                    detail += f"（弯心 {m.apex_spd - ref_m.apex_spd:+.0f} km/h）"
        insights.append(detail + "。")

    lock_by_c: dict[int, int] = {}
    ovl_total = 0
    for (_, cidx), m in report.corner_metrics.items():
        lock_by_c[cidx] = lock_by_c.get(cidx, 0) + m.front_lock_frames
        ovl_total += m.overlap_frames
    if lock_by_c:
        lc_idx, lc_n = max(lock_by_c.items(), key=lambda kv: kv[1])
        if lc_n >= 40:
            insights.append(
                f"前轮锁死集中区：C{lc_idx}（累计 {lc_n} 帧）— 开始打方向时请同步把刹车泄至 30% 以下。"
            )
    if report.peak_tire_temp_f >= OVERHEAT_TEMP_F:
        insights.append(
            f"胎温峰值偏高：{report.peak_tire_temp_f:.0f}°F（超过 {OVERHEAT_TEMP_F:.0f}°F）— 连续弯出弯控制油门斜率可显著减少连锁打滑。"
        )
    if ovl_total >= 45:
        insights.append(f"检测到弯中油刹同时踩（累计 {ovl_total} 帧），易导致车尾动态骤变。")
    if not insights:
        insights.append(f"本节发挥稳定：最快圈 {report.best_lap_time_s:.2f}s，刹车抖动率仅 {report.avg_brake_jitter_pct:.2f}%。")
    report.insights = insights[:5]
    return report
