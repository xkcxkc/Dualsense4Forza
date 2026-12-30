"""Post-race auto-coach tab with 2D mistake heatmap, lap table, and dual-lap corner overlay."""
from __future__ import annotations

import logging
from pathlib import Path
from threading import Thread

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from lang import t
from modules.telemetry import SessionReport, analyze_session

log = logging.getLogger(__name__)

_BG = "#0E1117"
_CARD = "#161B22"
_BORDER = "#262D3A"
_TEXT = "#E6EDF3"
_MUTED = "#8B949E"
_GREEN = "#3FB950"
_RED = "#F85149"
_ORANGE = "#F0883E"
_YELLOW = "#E3B341"
_BLUE = "#58A6FF"
_CYAN = "#45D6DE"


def _fmt_time(s: float) -> str:
    if s <= 0:
        return "--:--.--"
    m = int(s) // 60
    r = s - m * 60
    return f"{m}:{r:05.2f}" if m > 0 else f"{r:.2f}s"


class TrackMapWidget(QWidget):
    """Clickable 2D track outline with corner markers and filtered mistake heatmap."""

    cornerSelected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 260)
        self._report: SessionReport | None = None
        self._selected_corner = 1
        self._filters = {"lockup": True, "oversteer": True, "overheat": True, "rewind": True, "offtrack": True}
        self._screen_corners: list[tuple[int, float, float]] = []

    def set_report(self, report: SessionReport | None, selected_corner: int = 1) -> None:
        self._report = report
        self._selected_corner = selected_corner
        self.update()

    def set_selected_corner(self, corner_idx: int) -> None:
        self._selected_corner = corner_idx
        self.update()

    def set_filters(self, show_lockup: bool, show_slide_heat: bool, show_rewind_off: bool) -> None:
        self._filters["lockup"] = show_lockup
        self._filters["oversteer"] = show_slide_heat
        self._filters["overheat"] = show_slide_heat
        self._filters["rewind"] = show_rewind_off
        self._filters["offtrack"] = show_rewind_off
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._screen_corners:
            px, py = event.position().x(), event.position().y()
            best_c, best_d2 = None, 22.0 ** 2
            for cidx, cx, cy in self._screen_corners:
                d2 = (cx - px) ** 2 + (cy - py) ** 2
                if d2 < best_d2:
                    best_d2 = d2
                    best_c = cidx
            if best_c is not None:
                self._selected_corner = best_c
                self.update()
                self.cornerSelected.emit(best_c)
                event.accept()
                return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            w, h = float(self.width()), float(self.height())
            p.setBrush(QColor(_CARD))
            p.setPen(QPen(QColor(_BORDER), 1.0))
            p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 9, 9)

            rep = self._report
            if not rep or len(rep.track_xy) < 3:
                p.setPen(QColor(_MUTED))
                p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, t("Pick a session to view 2D track map"))
                return

            xs = [pt[0] for pt in rep.track_xy]
            zs = [pt[1] for pt in rep.track_xy]
            min_x, max_x = min(xs), max(xs)
            min_z, max_z = min(zs), max(zs)
            span_x = max(1.0, max_x - min_x)
            span_z = max(1.0, max_z - min_z)
            pad = 28.0
            scale = min((w - 2 * pad) / span_x, (h - 2 * pad - 14) / span_z)
            ox = (w - span_x * scale) / 2.0
            oy = (h - 14 - span_z * scale) / 2.0 + 14

            def to_screen(x: float, z: float) -> tuple[float, float]:
                return ox + (x - min_x) * scale, oy + (max_z - z) * scale

            # Track line
            path = QPainterPath()
            for i, (tx, tz) in enumerate(rep.track_xy):
                sx, sy = to_screen(tx, tz)
                if i == 0:
                    path.moveTo(sx, sy)
                else:
                    path.lineTo(sx, sy)
            p.setPen(QPen(QColor("#384457"), 7.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
            p.setPen(QPen(QColor("#9AA8BC"), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)

            # Start/Finish tick
            sx0, sy0 = to_screen(*rep.track_xy[0])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QPointF(sx0, sy0), 4.5, 4.5)

            # Mistake dots
            for m in rep.mistakes:
                if not self._filters.get(m.kind, True):
                    continue
                mx, my = to_screen(m.x, m.z)
                if m.kind == "lockup":
                    p.setBrush(QColor(248, 81, 73, 210))
                    p.setPen(Qt.NoPen)
                    p.drawEllipse(QPointF(mx, my), 4.2, 4.2)
                elif m.kind in ("oversteer", "overheat"):
                    p.setBrush(QColor(240, 136, 62, 195))
                    p.setPen(Qt.NoPen)
                    p.drawEllipse(QPointF(mx, my), 4.0, 4.0)
                elif m.kind == "rewind":
                    poly = QPolygonF([
                        QPointF(mx, my - 6.5), QPointF(mx + 6.5, my),
                        QPointF(mx, my + 6.5), QPointF(mx - 6.5, my),
                    ])
                    p.setBrush(QColor(_YELLOW))
                    p.setPen(QPen(QColor("#0E1117"), 1.0))
                    p.drawPolygon(poly)
                else:
                    p.setBrush(QColor(227, 179, 65, 160))
                    p.setPen(Qt.NoPen)
                    p.drawRect(QRectF(mx - 3, my - 3, 6, 6))

            # Clickable corner markers
            self._screen_corners = []
            font = QFont(p.font())
            font.setPixelSize(10)
            font.setBold(True)
            p.setFont(font)
            for c in rep.corners:
                cx, cy = to_screen(c.x, c.z)
                self._screen_corners.append((c.index, cx, cy))
                selected = c.index == self._selected_corner
                if selected:
                    p.setPen(QPen(QColor(_CYAN), 2.2))
                    p.setBrush(QColor(69, 214, 222, 60))
                    p.drawEllipse(QPointF(cx, cy), 14.0, 14.0)
                p.setPen(QPen(QColor(_CYAN if selected else _BLUE), 1.4))
                p.setBrush(QColor(_BG))
                p.drawEllipse(QPointF(cx, cy), 9.5, 9.5)
                p.setPen(QColor(_CYAN if selected else _TEXT))
                p.drawText(QRectF(cx - 10, cy - 10, 20, 20), Qt.AlignCenter, str(c.index))

            # Tiny legend
            font.setPixelSize(10)
            font.setBold(False)
            p.setFont(font)
            lx = 12.0
            for color, label in ((_RED, "锁死"), (_ORANGE, "甩尾/过热"), (_YELLOW, "倒带/出界")):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(color))
                p.drawEllipse(QPointF(lx, 13), 3.5, 3.5)
                p.setPen(QColor(_MUTED))
                p.drawText(QRectF(lx + 6, 5, 62, 16), Qt.AlignLeft | Qt.AlignVCenter, label)
                lx += 68.0


class CornerCompareWidget(QWidget):
    """3-band synchronized corner overlay: Speed, Brake/Throttle, Steer/Rear Temp."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(215)
        self._report: SessionReport | None = None
        self._corner_idx = 1
        self._compare_lap = 0

    def set_selection(self, report: SessionReport | None, corner_idx: int, compare_lap: int) -> None:
        self._report = report
        self._corner_idx = corner_idx
        self._compare_lap = compare_lap
        self.update()

    def paintEvent(self, event) -> None:
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            w, h = float(self.width()), float(self.height())
            p.setBrush(QColor(_CARD))
            p.setPen(QPen(QColor(_BORDER), 1.0))
            p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 9, 9)

            rep = self._report
            if not rep or not rep.corners or rep.best_lap_num is None:
                p.setPen(QColor(_MUTED))
                p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, t("Click a corner on the track map to compare laps"))
                return

            ref_m = rep.corner_metrics.get((rep.best_lap_num, self._corner_idx))
            cmp_m = rep.corner_metrics.get((self._compare_lap, self._corner_idx))
            if ref_m is None and cmp_m is None:
                p.setPen(QColor(_MUTED))
                p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "该弯无足够对比数据")
                return

            header = f"弯角 C{self._corner_idx}  ·  基准 Lap {rep.best_lap_num}（实线）"
            if cmp_m is not None and self._compare_lap != rep.best_lap_num:
                header += f"  vs  对比 Lap {self._compare_lap}（虚线）  |  耗时 {cmp_m.delta_to_best_s:+.2f}s"
                if ref_m is not None:
                    header += f"  ·  弯心 {cmp_m.apex_spd - ref_m.apex_spd:+.0f} km/h"
                    if cmp_m.brake_start_rel_m is not None and ref_m.brake_start_rel_m is not None:
                        shift = cmp_m.brake_start_rel_m - ref_m.brake_start_rel_m
                        header += f"  ·  刹车{'晚' if shift > 0 else '早'} {abs(shift):.0f}m"
                header += f"  ·  峰值后胎 {cmp_m.max_rear_temp_f:.0f}°F"
            elif ref_m is not None:
                header += f"  |  弯心 {ref_m.apex_spd:.0f} km/h  ·  峰值刹车 {ref_m.peak_brake_pct:.0f}%  ·  后胎 {ref_m.max_rear_temp_f:.0f}°F"

            font = QFont(p.font())
            font.setPixelSize(12)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor(_TEXT))
            p.drawText(QRectF(12, 6, w - 24, 20), Qt.AlignLeft | Qt.AlignVCenter, header)

            # 3 bands
            pad_l, pad_r = 56.0, 14.0
            plot_w = max(50.0, w - pad_l - pad_r)
            top = 30.0
            usable_h = h - top - 18.0
            gap = 8.0
            bh = max(28.0, (usable_h - 2 * gap) / 3.0)

            all_spds = []
            for m in (ref_m, cmp_m):
                if m is not None:
                    all_spds.extend(m.trace.speed_kmh)
            spd_lo = max(0.0, min(all_spds) - 10.0) if all_spds else 0.0
            spd_hi = max(spd_lo + 40.0, (max(all_spds) + 10.0) if all_spds else 250.0)

            bands = (
                (0, "速度", spd_lo, spd_hi, [("speed_kmh", _CYAN, _CYAN)]),
                (1, "油/刹%", 0.0, 100.0, [("brake_pct", _RED, _RED), ("accel_pct", _GREEN, _GREEN)]),
                (2, "舵% / 胎温", -100.0, 100.0, [("steer_pct", _BLUE, _BLUE)]),
            )

            font.setPixelSize(10)
            font.setBold(False)
            p.setFont(font)
            for idx, title, ylo, yhi, series in bands:
                by = top + idx * (bh + gap)
                p.setPen(QPen(QColor(_BORDER), 1.0))
                p.setBrush(QColor("#10151E"))
                p.drawRect(QRectF(pad_l, by, plot_w, bh))
                # Apex 0m vertical marker
                mx = pad_l + plot_w * 0.5
                p.setPen(QPen(QColor("#3E4C63"), 1.0, Qt.DashLine))
                p.drawLine(QPointF(mx, by), QPointF(mx, by + bh))
                p.setPen(QColor(_MUTED))
                p.drawText(QRectF(6, by, pad_l - 10, bh), Qt.AlignRight | Qt.AlignVCenter, title)

                def draw_trace(m, field: str, color: str, dashed: bool, vlo=ylo, vhi=yhi):
                    if m is None:
                        return
                    vals = getattr(m.trace, field)
                    rels = m.trace.rel_dist_m
                    if not vals:
                        return
                    path = QPainterPath()
                    for j, (rx, val) in enumerate(zip(rels, vals)):
                        px = pad_l + plot_w * ((rx + 180.0) / 360.0)
                        norm = max(0.0, min(1.0, (val - vlo) / max(1e-3, vhi - vlo)))
                        py = by + bh * (1.0 - norm)
                        if j == 0:
                            path.moveTo(px, py)
                        else:
                            path.lineTo(px, py)
                    pen = QPen(QColor(color), 1.9 if dashed else 1.5, Qt.DashLine if dashed else Qt.SolidLine)
                    if not dashed:
                        col = QColor(color)
                        col.setAlpha(155)
                        pen.setColor(col)
                    p.setPen(pen)
                    p.drawPath(path)

                for field, c_ref, c_cmp in series:
                    draw_trace(ref_m, field, c_ref, False)
                    if cmp_m is not None and cmp_m is not ref_m:
                        draw_trace(cmp_m, field, c_cmp, True)
                if idx == 2:
                    # Rear tire temp overlay (180..260°F mapped onto band 2)
                    draw_trace(ref_m, "rear_temp_f", _ORANGE, False, 180.0, 260.0)
                    if cmp_m is not None and cmp_m is not ref_m:
                        draw_trace(cmp_m, "rear_temp_f", _ORANGE, True, 180.0, 260.0)

            p.setPen(QColor(_MUTED))
            for rel, lbl in ((-180, "-180m"), (-90, "-90m"), (0, "弯心 0m"), (90, "+90m"), (180, "+180m")):
                tx = pad_l + plot_w * ((rel + 180.0) / 360.0)
                p.drawText(QRectF(tx - 32, h - 17, 64, 15), Qt.AlignCenter, lbl)


class CoachTabWidget(QWidget):
    """Post-race session review tab with async CSV analysis."""

    _reportReady = Signal(int, object)

    def __init__(self, engine, status_cb=None, parent=None):
        super().__init__(parent)
        self.engine = engine
        self._status_cb = status_cb
        self._report: SessionReport | None = None
        self._load_seq = 0
        self._selected_corner = 1
        self._compare_lap = 0
        self._sessions_loaded = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        # Top toolbar
        bar = QHBoxLayout()
        bar.addWidget(QLabel(t("Session")))
        self.session_box = QComboBox()
        self.session_box.setMinimumWidth(280)
        self.session_box.currentIndexChanged.connect(self._combo_changed)
        bar.addWidget(self.session_box, 1)
        for text, cb in (
            ("Refresh", self.refresh_sessions),
            ("Pick CSV...", self._pick_csv),
            ("Set as Live Delta PB", self._seed_delta),
        ):
            btn = QPushButton(t(text))
            btn.clicked.connect(lambda _=False, f=cb: f())
            bar.addWidget(btn)
        self.chk_lock = QCheckBox(t("Lockup"))
        self.chk_slide = QCheckBox("甩尾/过热")
        self.chk_rw = QCheckBox("倒带/出界")
        for chk in (self.chk_lock, self.chk_slide, self.chk_rw):
            chk.setChecked(True)
            chk.toggled.connect(self._apply_filters)
            bar.addWidget(chk)
        layout.addLayout(bar)

        # KPI strip + insights
        kpi_row = QHBoxLayout()
        self.kpi_labels: dict[str, QLabel] = {}
        for key, title in (
            ("best", "最快净圈"),
            ("theo", "理论最优"),
            ("rw", "倒带次数"),
            ("jit", "刹车抖动"),
            ("tmp", "胎温峰值"),
        ):
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            bl.setContentsMargins(8, 2, 8, 6)
            lbl = QLabel("--")
            lbl.setStyleSheet("font-size:15px;font-weight:700;color:#E6EDF3")
            lbl.setAlignment(Qt.AlignCenter)
            bl.addWidget(lbl)
            self.kpi_labels[key] = lbl
            kpi_row.addWidget(box, 1)
        layout.addLayout(kpi_row)

        self.insights_lbl = QLabel("选择或录制一场比赛即可自动生成复盘诊断。")
        self.insights_lbl.setWordWrap(True)
        self.insights_lbl.setStyleSheet(
            "background:#161B22;border:1px solid #262D3A;border-radius:8px;padding:8px 12px;color:#C9D1D9"
        )
        layout.addWidget(self.insights_lbl)

        # Middle split: 2D track map | lap table + corner selector
        mid = QSplitter(Qt.Horizontal)
        self.track_map = TrackMapWidget()
        self.track_map.cornerSelected.connect(self._select_corner)
        mid.addWidget(self.track_map)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.lap_table = QTableWidget(0, 7)
        self.lap_table.setHorizontalHeaderLabels(["圈", "圈速", "胎耗%", "锁死%", "甩尾%", "出界%", "倒带"])
        self.lap_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.lap_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.lap_table.verticalHeader().hide()
        self.lap_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.lap_table.cellClicked.connect(self._lap_clicked)
        rl.addWidget(self.lap_table, 1)

        crow = QHBoxLayout()
        crow.addWidget(QLabel("选择弯角对比:"))
        self.corner_box = QComboBox()
        self.corner_box.currentIndexChanged.connect(self._corner_combo_changed)
        crow.addWidget(self.corner_box, 1)
        rl.addLayout(crow)
        mid.addWidget(right)
        mid.setStretchFactor(0, 1)
        mid.setStretchFactor(1, 1)
        layout.addWidget(mid, 1)

        self.compare = CornerCompareWidget()
        layout.addWidget(self.compare)

        self._reportReady.connect(self._on_report_ready)

    def _status(self, text: str) -> None:
        if self._status_cb is not None:
            self._status_cb(text)

    def ensure_loaded(self) -> None:
        if not self._sessions_loaded:
            self.refresh_sessions(auto_load_first=True)

    def refresh_sessions(self, auto_load_first: bool = False) -> None:
        self._sessions_loaded = True
        try:
            items = self.engine.recent_sessions(40)
        except OSError as exc:
            self._status(str(exc))
            return
        prev = self.session_box.currentData()
        self.session_box.blockSignals(True)
        self.session_box.clear()
        for it in items:
            label = f"{it.started_at}  ·  车 #{it.car_ordinal}  ·  赛道 {it.track_ordinal}  ·  {it.laps} 圈"
            self.session_box.addItem(label, str(it.path))
        if prev:
            idx = self.session_box.findData(prev)
            if idx >= 0:
                self.session_box.setCurrentIndex(idx)
        self.session_box.blockSignals(False)
        if auto_load_first and self.session_box.count() > 0 and self._report is None:
            self.load_session(self.session_box.currentData())

    def _pick_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("Pick CSV..."), str(self.engine.recordings_dir()), "CSV (*.csv)"
        )
        if path:
            self.load_session(path)

    def _combo_changed(self, idx: int) -> None:
        path = self.session_box.itemData(idx)
        if path:
            self.load_session(path)

    def load_session(self, csv_path: Path | str) -> None:
        path = str(csv_path)
        if not path or not Path(path).is_file():
            return
        self._load_seq += 1
        seq = self._load_seq
        self.insights_lbl.setText(f"正在分析遥测：{Path(path).name} ...")
        idx = self.session_box.findData(path)
        if idx >= 0:
            self.session_box.blockSignals(True)
            self.session_box.setCurrentIndex(idx)
            self.session_box.blockSignals(False)

        def worker():
            try:
                rep = analyze_session(path)
            except Exception as exc:
                log.exception("复盘分析失败")
                rep = SessionReport(csv_path=path, insights=[f"分析失败：{exc}"])
            self._reportReady.emit(seq, rep)

        Thread(target=worker, daemon=True).start()

    def _on_report_ready(self, seq: int, report: SessionReport) -> None:
        if seq != self._load_seq:
            return
        self.apply_report(report)

    def apply_report(self, rep: SessionReport) -> None:
        """Apply a computed SessionReport directly (also used by headless tests)."""
        self._report = rep
        self.kpi_labels["best"].setText(
            f"Lap {rep.best_lap_num} · {_fmt_time(rep.best_lap_time_s)}" if rep.best_lap_num is not None else "--"
        )
        self.kpi_labels["theo"].setText(
            f"{_fmt_time(rep.theoretical_best_s)} (-{rep.potential_gain_s:.2f}s)"
            if rep.potential_gain_s >= 0.01 else _fmt_time(rep.theoretical_best_s)
        )
        self.kpi_labels["rw"].setText(str(rep.total_rewinds))
        self.kpi_labels["jit"].setText(f"{rep.avg_brake_jitter_pct:.2f}%")
        self.kpi_labels["tmp"].setText(f"{rep.peak_tire_temp_f:.0f}°F" if rep.peak_tire_temp_f > 0 else "--")
        self.insights_lbl.setText("\n".join(f"• {line}" for line in rep.insights))

        # Populate lap table
        self.lap_table.setRowCount(len(rep.laps))
        best_ln = rep.best_lap_num
        cmp_ln = best_ln if best_ln is not None else 0
        for row, lap in enumerate(rep.laps):
            vals = (
                f"L{lap.lap_num}" + (" ★" if lap.lap_num == best_ln else ""),
                _fmt_time(lap.lap_time_s),
                f"{lap.wear_end_pct:.1f}",
                f"{lap.front_lock_pct:.1f}",
                f"{lap.oversteer_pct:.1f}",
                f"{lap.offtrack_pct:.1f}",
                str(lap.rewind_count),
            )
            for col, text in enumerate(vals):
                cell = QTableWidgetItem(text)
                cell.setData(Qt.UserRole, lap.lap_num)
                if lap.lap_num == best_ln:
                    cell.setForeground(QColor(_GREEN))
                elif lap.rewind_count > 0:
                    cell.setForeground(QColor(_YELLOW))
                self.lap_table.setItem(row, col, cell)
        if rep.laps:
            # Default compare lap to a non-best lap with biggest mistake/rewinds if available
            others = [l for l in rep.laps if l.lap_num != best_ln]
            if others:
                worst = max(others, key=lambda l: (l.rewind_count, l.offtrack_pct, l.lap_time_s))
                cmp_ln = worst.lap_num
        self._compare_lap = cmp_ln

        # Populate corner box
        self.corner_box.blockSignals(True)
        self.corner_box.clear()
        for c in rep.corners:
            dir_zh = "右" if c.direction == "RIGHT" else "左"
            self.corner_box.addItem(f"C{c.index} ({dir_zh} · {c.apex_spd:.0f} km/h)", c.index)
        self.corner_box.blockSignals(False)
        self._selected_corner = rep.corners[0].index if rep.corners else 1
        # If there is a corner with biggest time loss on compare lap, preselect it
        if rep.corners and best_ln is not None and cmp_ln != best_ln:
            losses = [
                (rep.corner_metrics[(cmp_ln, c.index)].delta_to_best_s, c.index)
                for c in rep.corners
                if (cmp_ln, c.index) in rep.corner_metrics
            ]
            if losses:
                self._selected_corner = max(losses)[1]
                pos = self.corner_box.findData(self._selected_corner)
                if pos >= 0:
                    self.corner_box.blockSignals(True)
                    self.corner_box.setCurrentIndex(pos)
                    self.corner_box.blockSignals(False)

        self.track_map.set_report(rep, self._selected_corner)
        self._apply_filters()
        self.compare.set_selection(rep, self._selected_corner, self._compare_lap)

    def _apply_filters(self) -> None:
        self.track_map.set_filters(
            self.chk_lock.isChecked(),
            self.chk_slide.isChecked(),
            self.chk_rw.isChecked(),
        )

    def _select_corner(self, corner_idx: int) -> None:
        self._selected_corner = corner_idx
        pos = self.corner_box.findData(corner_idx)
        if pos >= 0:
            self.corner_box.blockSignals(True)
            self.corner_box.setCurrentIndex(pos)
            self.corner_box.blockSignals(False)
        self.track_map.set_selected_corner(corner_idx)
        self.compare.set_selection(self._report, self._selected_corner, self._compare_lap)

    def _corner_combo_changed(self, idx: int) -> None:
        cidx = self.corner_box.itemData(idx)
        if cidx is not None:
            self._select_corner(int(cidx))

    def _lap_clicked(self, row: int, _col: int) -> None:
        item = self.lap_table.item(row, 0)
        if item is not None:
            self._compare_lap = int(item.data(Qt.UserRole))
            self.compare.set_selection(self._report, self._selected_corner, self._compare_lap)

    def _seed_delta(self) -> None:
        if self._report is None:
            self._status("请先加载一场比赛 CSV")
            return
        ok = self.engine.seed_delta_from_csv(self._report.csv_path)
        self._status("✓ 已更新实时 Delta 参考圈 PB" if ok else "当前已有更快的 PB 或未找到干净完整圈")
