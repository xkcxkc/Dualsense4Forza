"""驾驶舱仅绘制引擎快照，不直接访问设备。"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from lang import t
from modules.engine import LiveSnapshot

BG, CARD, BORDER, TEXT, MUTED = "#0E1117", "#161B22", "#262D3A", "#E6EDF3", "#8B949E"
GREEN, RED, BLUE, AMBER, PURPLE, CYAN = (
    "#3FB950", "#F85149", "#58A6FF", "#D29922", "#A371F7", "#45D6DE")
LEFT = Qt.AlignVCenter | Qt.AlignLeft
RIGHT = Qt.AlignVCenter | Qt.AlignRight


def _label(p, x, y, width, text, color=TEXT, align=LEFT):
    p.setPen(QColor(color))
    p.drawText(QRectF(x, y - 10, width, 20), align,
               p.fontMetrics().elidedText(text, Qt.ElideRight, int(width)))


def _box(p, x, y, w, h, fill, border=None, radius=5):
    p.setPen(QPen(QColor(border)) if border else Qt.NoPen)
    p.setBrush(QColor(fill))
    p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)
    p.setBrush(Qt.NoBrush)


def _bar(p, x, y, width, value, color, height=7):
    _box(p, x, y, width, height, BORDER, radius=3)
    if value > 0:
        _box(p, x, y, width * min(1, value), height, color, radius=3)


def _line(p, x, y, end_x, end_y, color=BORDER, dashed=False):
    p.setPen(QPen(QColor(color), 1, Qt.DashLine if dashed else Qt.SolidLine))
    p.drawLine(QPointF(x, y), QPointF(end_x, end_y))


class _Panel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.snapshot = LiveSnapshot()
        self.setMinimumSize(350, 173)

    def set_snapshot(self, snapshot):
        self.snapshot = snapshot
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            _box(p, 1, 1, self.width() - 2, self.height() - 2, CARD, BORDER, 10)
            p.translate(15, 0)
            w = self.width() - 30
            font = p.font()
            font.setPixelSize(14)
            font.setBold(True)
            p.setFont(font)
            _label(p, 0, 20, w, t(self.title))
            font.setPixelSize(12)
            font.setBold(False)
            p.setFont(font)
            p.translate(0, 38)
            self.draw(p, w, self.height() - 50, self.snapshot)


class InputTraceWidget(_Panel):
    title = "Inputs & Haptics Trace"

    def draw(self, p, w, h, s):
        series = (("accel", "Throttle", GREEN), ("brake", "Brake", RED),
                  ("steer", "Steer", BLUE), ("macro", "Macro (Big)", AMBER),
                  ("micro", "Micro (Small)", CYAN))
        bottom = h * .77
        for i in range(9):
            _line(p, w * i / 8, 24, w * i / 8, h)
        for i in range(5):
            y = 24 + (bottom - 24) * i / 4
            _line(p, 0, y, w, y, "#43516A" if i == 2 else BORDER, i == 2)
        for i, (key, label, color) in enumerate(series):
            _label(p, w * i / 5, 7, w / 5, t(label), color, Qt.AlignCenter)
            if not s.trace:
                continue
            path = QPainterPath()
            for j, point in enumerate(s.trace):
                x = w * (1 + (point.t - s.trace[-1].t) / 4)
                v = getattr(point, key)
                if key == "steer":
                    v = (v + 1) / 2
                y = h - v * (h - bottom - 4) if i >= 3 else bottom - v * (bottom - 24)
                if j:
                    path.lineTo(x, y)
                else:
                    path.moveTo(x, y)
            p.save()
            p.setClipRect(QRectF(0, 21, w, h - 19))
            p.setPen(QPen(QColor(color), 1.7 if i < 3 else 1.1))
            p.drawPath(path)
            if i >= 3:
                path.lineTo(w, h)
                path.lineTo(path.elementAt(0).x, h)
                fill = QColor(color)
                fill.setAlpha(45)
                p.fillPath(path, fill)
            p.restore()


class FourWheelGripWidget(_Panel):
    title = "4-Wheel Grip & Curbs"

    def draw(self, p, w, h, s):
        center = w / 2
        ch = h - 25
        _box(p, center - 21, 1, 42, ch - 2, BG, "#42526A", 15)
        _box(p, center - 15, ch * .25, 30, ch * .47, BORDER, "#42526A", 9)
        _line(p, center - 10, ch * .24, center + 10, ch * .24, BLUE)
        alerts = (s.front_lock_l, s.front_lock_r, s.rear_slip_l, s.rear_slip_r)
        cw, row = center - 43, ch / 2
        for i, name in enumerate(("FL", "FR", "RL", "RR")):
            x, y = (w - cw if i % 2 else 0), i // 2 * row
            slip = abs(s.tire_slip_ratios[i])
            alert = alerts[i] > .05
            color = RED if alert else GREEN
            edge = AMBER if s.wheel_curb[i] else RED if alert else BORDER
            if alert or s.wheel_curb[i]:
                glow = QColor(edge)
                glow.setAlpha(58)
                _box(p, x - 3, y - 2, cw + 6, row, glow)
            _box(p, x, y, cw, row - 4, "#311E26" if alert else BG, edge)
            _box(p, center + (24 if i % 2 else -34), y + row * .18, 10, row * .55, edge)
            _label(p, x + 8, y + 12, 24, name, edge if edge != BORDER else BLUE)
            temp = s.tire_temps[i]
            # Forza 数据包的原始胎温单位为华氏度，零表示无数据。
            temp_text = f"{(temp - 32) / 1.8:.0f}°C" if temp else "—°C"
            _label(p, x + 31, y + 12, cw - 39, f"{temp_text}   {s.tire_wear[i]:.0%}", TEXT, RIGHT)
            mode = t("Lockup" if i < 2 else "Wheelspin") if alert else f"{slip:.2f}"
            _label(p, x + 8, y + row - 17, 62, mode, color if alert else MUTED)
            _bar(p, x + 72, y + row - 20, cw - 80, slip, color)
        _label(p, 0, h - 9, 85, t("Oversteer"), MUTED)
        _bar(p, 88, h - 12, w - 140, s.oversteer_index, AMBER)
        _label(p, w - 50, h - 9, 50, f"{s.oversteer_index:.0%}", AMBER, RIGHT)


class FeedbackMonitorWidget(_Panel):
    title = "Triggers & Stereo VCM"

    def draw(self, p, w, h, s):
        _box(p, w - 75, -29, 75, 22, PURPLE if s.shift_cue_active else BORDER, radius=11)
        _label(p, w - 75, -18, 75, "SHIFT ↑", BG if s.shift_cue_active else MUTED, Qt.AlignCenter)
        half = (w - 24) / 2
        for x, key, mode, value in ((0, "L2", s.l2_label, s.l2_intensity),
                                     (half + 24, "R2", s.r2_label, s.r2_intensity)):
            color = next((c for k, c in (("LOCK", RED), ("WARN", AMBER), ("PURE_VCM", CYAN),
                                        ("MICRO_HF", BLUE)) if k in mode), GREEN if value else MUTED)
            _label(p, x, 10, half - 41, f"{key}   {mode}", color)
            _label(p, x + half - 42, 10, 42, f"{value:.0%}", TEXT, RIGHT)
            _bar(p, x, 26, half, value, color, 10)
        _line(p, 0, h * .37, w, h * .37)
        band = (w - 120) / 2
        for i, (title, macro, micro) in enumerate((
                ("Left VCM", s.macro_left, s.micro_left),
                ("Right VCM", s.macro_right, s.micro_right))):
            x = 100 + i * (band + 20)
            _label(p, x, h * .51, band, t(title), MUTED, Qt.AlignCenter)
            for y, label, val, color in ((h * .7, "Macro (Big)", macro, AMBER),
                                         (h * .91, "Micro (Small)", micro, CYAN)):
                if not i:
                    _label(p, 0, y, 98, t(label), color)
                _bar(p, x, y - 5, band - 40, val, color, 10)
                _label(p, x + band - 40, y, 40, f"{val:.0%}", TEXT, RIGHT)


class DynoShiftWidget(_Panel):
    title = "Auto-Learned Dyno & Optimal Shift"

    def draw(self, p, w, h, s):
        d = s.dyno
        if not d or d.samples < 3 or min(len(d.rpm_bins), len(d.power_kw)) < 2:
            _label(p, 0, h / 2, w, t("Waiting for full-throttle telemetry..."), MUTED, Qt.AlignCenter)
            return
        cut = d.observed_max_rpm or s.observed_max_rpm
        limit = max(1, cut, s.rpm, *d.rpm_bins, *d.gear_shift_rpms.values()) * 1.05
        power = max(1, d.peak_power_kw, *d.power_kw)
        bottom = h - 22

        def x(rpm):
            return 5 + rpm * (w - 10) / limit

        def y(kw):
            return bottom - kw * (bottom - 41) / power

        _label(p, 0, 8, w / 2, f'{t("Peak")}  {d.peak_power_kw:.0f} kW @ {d.peak_power_rpm:.0f}', GREEN)
        _label(p, w / 2, 8, w / 2, f'{t("Samples")} {d.samples}   {t("Confidence")} {d.learned_confidence:.0%}', MUTED, RIGHT)
        for i in range(5):
            _line(p, 0, y(power * i / 4), w, y(power * i / 4))
        curve = QPainterPath()
        curve.moveTo(x(d.rpm_bins[0]), y(d.power_kw[0]))
        for rpm, kw in zip(d.rpm_bins, d.power_kw):
            curve.lineTo(x(rpm), y(kw))
        p.setPen(QPen(QColor(GREEN), 2.5))
        p.drawPath(curve)
        p.setBrush(QColor(GREEN))
        p.drawEllipse(QPointF(x(d.peak_power_rpm), y(d.peak_power_kw)), 4, 4)
        groups = {}
        for gear, rpm in sorted(d.gear_shift_rpms.items(), key=lambda pair: pair[1]):
            if rpm <= 0:
                continue
            pos = x(rpm)
            _line(p, pos, 39, pos, bottom, PURPLE, True)
            if groups and pos - next(reversed(groups)) < 28:
                groups[next(reversed(groups))].append(str(gear))
            else:
                groups[pos] = [str(gear)]
        for pos, gears in groups.items():
            _label(p, min(w - 62, pos - 31), 28, 62, "/".join(gears), PURPLE, Qt.AlignCenter)
        if cut:
            _line(p, x(cut), 36, x(cut), bottom, RED, True)
            _label(p, w - 118, h - 8, 118, f'{t("Cut")}  {cut:.0f}', RED, RIGHT)
        _line(p, x(s.rpm), 35, x(s.rpm), bottom, BLUE)
        _label(p, 0, h - 8, 110, f"{s.rpm:.0f} RPM", BLUE)
        if s.shift_optimal_rpm:
            _label(p, 110, h - 8, w - 228, f"↑ {s.shift_optimal_rpm:.0f}", PURPLE, Qt.AlignCenter)
