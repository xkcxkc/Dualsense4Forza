"""Minimalist click-through in-game HUD overlays for FM8 (mirror delta+shift & pedal trace)."""
from __future__ import annotations

import ctypes
import math
import os
import sys
from ctypes import wintypes
from time import monotonic
from typing import Callable

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

from modules.config.settings import Settings
from modules.engine import LiveSnapshot, RuntimeEngine, TracePoint

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

_GREEN = QColor("#3FB950")
_AMBER = QColor("#E3B341")
_RED = QColor("#FF4D4F")
_CYAN_WHITE = QColor("#E6F7FF")
_MUTED = QColor("#9AA6B2")
_TEXT = QColor("#F0F6FC")
_ACCENT = QColor("#58A6FF")


def _can_use_win32_exstyle() -> bool:
    return (
        sys.platform == "win32"
        and QApplication.instance() is not None
        and os.getenv("QT_QPA_PLATFORM", "").lower() != "offscreen"
        and QApplication.platformName() != "offscreen"
    )


def _apply_win32_click_through(hwnd: int, click_through: bool) -> None:
    if not hwnd or not _can_use_win32_exstyle():
        return
    try:
        user32 = ctypes.windll.user32
        is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
        get_fn = user32.GetWindowLongPtrW if is_64 else user32.GetWindowLongW
        set_fn = user32.SetWindowLongPtrW if is_64 else user32.SetWindowLongW
        get_fn.argtypes = [wintypes.HWND, ctypes.c_int]
        get_fn.restype = ctypes.c_ssize_t
        set_fn.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_fn.restype = ctypes.c_ssize_t
        style = int(get_fn(wintypes.HWND(hwnd), GWL_EXSTYLE))
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if click_through:
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        set_fn(wintypes.HWND(hwnd), GWL_EXSTYLE, style)
    except (OSError, AttributeError, ValueError, TypeError):
        pass


def _fmt_lap(seconds: float) -> str:
    if seconds <= 0:
        return "--:--.--"
    m = int(seconds) // 60
    s = seconds - m * 60
    return f"{m}:{s:05.2f}"


def _sample_trace() -> list[TracePoint]:
    """Synthetic trail-brake -> throttle curve shown while positioning the HUD."""
    pts: list[TracePoint] = []
    for i in range(60):
        t = i * (4.0 / 59.0)
        if t < 0.8:
            b, a = 0.0, 1.0
        elif t < 1.1:
            u = (t - 0.8) / 0.3
            b, a = 0.82 * u, max(0.0, 1.0 - 3.5 * u)
        elif t < 2.2:
            u = (t - 1.1) / 1.1
            b, a = 0.82 * (1.0 - u) ** 1.4, 0.0
        elif t < 3.0:
            u = (t - 2.2) / 0.8
            b, a = 0.0, 0.25 + 0.75 * u
        else:
            b, a = 0.0, 1.0
        pts.append(TracePoint(t=t, accel=a, brake=b, steer=0.0, macro=0.0, micro=0.0))
    return pts


class _BaseHUDWindow(QWidget):
    base_w: int = 320
    base_h: int = 64

    def __init__(self, label: str, on_moved: Callable[[float, float], None] | None = None):
        super().__init__(None)
        self._label = label
        self._on_moved = on_moved
        self._drag_mode = False
        self._drag_offset: QPoint | None = None
        self._scale = 1.0
        self._norm_x = 0.5
        self._norm_y = 0.5
        self._snapshot = LiveSnapshot()
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
        )
        self.resize(self.base_w, self.base_h)
        self.setWindowOpacity(0.85)

    def _screen_geometry(self):
        scr = QGuiApplication.primaryScreen()
        return scr.geometry() if scr is not None else None

    def set_snapshot(self, snap: LiveSnapshot) -> None:
        self._snapshot = snap
        self.update()

    def apply_scale_and_opacity(self, scale: float, opacity: float) -> None:
        s = max(0.7, min(1.5, float(scale)))
        op = max(0.25, min(1.0, float(opacity)))
        self._scale = s
        self.resize(round(self.base_w * s), round(self.base_h * s))
        self.setWindowOpacity(op)
        self.place_normalized(self._norm_x, self._norm_y)
        self.update()

    def place_normalized(self, x_ratio: float, y_ratio: float) -> None:
        self._norm_x = max(0.05, min(0.95, float(x_ratio)))
        self._norm_y = max(0.04, min(0.96, float(y_ratio)))
        geom = self._screen_geometry()
        if geom is None:
            return
        cx = geom.left() + self._norm_x * geom.width()
        cy = geom.top() + self._norm_y * geom.height()
        x = int(round(cx - self.width() / 2))
        y = int(round(cy - self.height() / 2))
        x = max(geom.left(), min(geom.right() - self.width(), x))
        y = max(geom.top(), min(geom.bottom() - self.height(), y))
        self.move(x, y)

    def set_drag_mode(self, unlocked: bool) -> None:
        self._drag_mode = bool(unlocked)
        was_visible = self.isVisible()
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        if not self._drag_mode:
            flags |= Qt.WindowTransparentForInput
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.OpenHandCursor if self._drag_mode else Qt.ArrowCursor)
        if was_visible:
            self.show()
        if self.testAttribute(Qt.WA_WState_Created):
            _apply_win32_click_through(int(self.winId()), not self._drag_mode)
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _apply_win32_click_through(int(self.winId()), not self._drag_mode)

    def mousePressEvent(self, event) -> None:
        if self._drag_mode and event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_mode and self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_mode and self._drag_offset is not None and event.button() == Qt.LeftButton:
            self._drag_offset = None
            self.setCursor(Qt.OpenHandCursor)
            geom = self._screen_geometry()
            if geom is not None and geom.width() > 0 and geom.height() > 0:
                cx = self.x() + self.width() / 2
                cy = self.y() + self.height() / 2
                self._norm_x = max(0.05, min(0.95, (cx - geom.left()) / geom.width()))
                self._norm_y = max(0.04, min(0.96, (cy - geom.top()) / geom.height()))
                if self._on_moved is not None:
                    self._on_moved(self._norm_x, self._norm_y)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _draw_backdrop(self, p: QPainter, w: float, h: float, radius: float = 9.0) -> None:
        p.setBrush(QColor(11, 15, 22, 178))
        if self._drag_mode:
            p.setPen(QPen(_ACCENT, 1.8, Qt.DashLine))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 34), 1.0))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), radius, radius)
        if self._drag_mode:
            f = QFont(p.font())
            f.setPixelSize(9)
            f.setBold(True)
            p.setFont(f)
            p.setPen(_ACCENT)
            p.drawText(QRectF(0, 0, w - 6, 14), Qt.AlignRight | Qt.AlignVCenter, f"拖拽 · {self._label}")


class MirrorDeltaShiftHUD(_BaseHUDWindow):
    """Compact GT3 10-LED shift strip + live delta bar placed under the rearview mirror."""

    base_w = 328
    base_h = 66

    def __init__(self, on_moved: Callable[[float, float], None] | None = None):
        super().__init__("秒差/换挡灯", on_moved)

    def paintEvent(self, event) -> None:
        s = self._snapshot
        preview = self._drag_mode and not s.is_race_on
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(self.width() / self.base_w, self.height() / self.base_h)
            w, h = float(self.base_w), float(self.base_h)
            self._draw_backdrop(p, w, h, 10.0)

            # Top row: 10-LED GT3 shift light strip
            if preview:
                lit_ratio = 0.62
                flash = False
            else:
                target_rpm = s.shift_optimal_rpm if s.shift_optimal_rpm > 0 else (s.observed_max_rpm or s.max_rpm) * 0.92
                if target_rpm > 0 and 1 <= s.gear <= 10:
                    lit_ratio = max(0.0, min(1.0, (s.rpm / target_rpm - 0.78) / 0.22))
                else:
                    lit_ratio = 0.0
                flash = bool(s.shift_cue_active or lit_ratio >= 0.99)

            flash_on = flash and (int(monotonic() * 12.0) % 2 == 0)
            led_count = 10
            gap = 5.0
            pad_x = 12.0
            led_w = (w - 2 * pad_x - (led_count - 1) * gap) / led_count
            led_h = 10.0
            led_y = 9.0
            lit_n = int(round(lit_ratio * led_count))
            for i in range(led_count):
                lx = pad_x + i * (led_w + gap)
                rect = QRectF(lx, led_y, led_w, led_h)
                if flash:
                    col = _CYAN_WHITE if flash_on else QColor(69, 214, 222, 90)
                elif i < lit_n:
                    col = _GREEN if i < 4 else (_AMBER if i < 7 else _RED)
                else:
                    col = QColor(42, 50, 62, 190)
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(rect, 3.5, 3.5)

            # Bottom row: Delta readout + bidirectional delta bar + PB
            has_ref = True if preview else s.delta_has_ref
            delta_s = -0.18 if preview else s.delta_s
            pb_s = 91.64 if preview else s.ref_lap_time_s

            font = QFont(p.font())
            font.setPixelSize(20)
            font.setBold(True)
            p.setFont(font)
            if has_ref:
                d_col = _GREEN if delta_s <= 0 else _RED
                d_txt = f"{delta_s:+.2f}s"
            else:
                d_col = _MUTED
                d_txt = "REF --"
            p.setPen(d_col)
            p.drawText(QRectF(12, 26, 88, 30), Qt.AlignLeft | Qt.AlignVCenter, d_txt)

            # Centered bidirectional bar (-1.5s .. 0 .. +1.5s)
            bx, by, bw, bh = 106.0, 36.0, 128.0, 10.0
            mid = bx + bw / 2.0
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(34, 42, 54, 210))
            p.drawRoundedRect(QRectF(bx, by, bw, bh), 4.0, 4.0)
            if has_ref:
                frac = max(-1.0, min(1.0, delta_s / 1.5))
                if frac < 0:
                    fill_w = -frac * (bw / 2.0)
                    p.setBrush(_GREEN)
                    p.drawRoundedRect(QRectF(mid - fill_w, by, fill_w, bh), 3.0, 3.0)
                elif frac > 0:
                    fill_w = frac * (bw / 2.0)
                    p.setBrush(_RED)
                    p.drawRoundedRect(QRectF(mid, by, fill_w, bh), 3.0, 3.0)
            p.setPen(QPen(QColor(255, 255, 255, 160), 1.5))
            p.drawLine(QPointF(mid, by - 2), QPointF(mid, by + bh + 2))

            font.setPixelSize(11)
            font.setBold(False)
            p.setFont(font)
            p.setPen(_MUTED)
            pb_txt = f"PB {_fmt_lap(pb_s)}" if has_ref else "记录首圈"
            p.drawText(QRectF(240, 28, 76, 26), Qt.AlignRight | Qt.AlignVCenter, pb_txt)


class PedalTraceHUD(_BaseHUDWindow):
    """Minimalist 4-second brake/throttle trace with % bars placed over the car body."""

    base_w = 368
    base_h = 106

    def __init__(self, on_moved: Callable[[float, float], None] | None = None):
        super().__init__("油刹曲线", on_moved)

    def paintEvent(self, event) -> None:
        s = self._snapshot
        trace = s.trace if s.trace else (_sample_trace() if self._drag_mode else [])
        preview = not s.trace and self._drag_mode
        brake_pct = round((trace[-1].brake if preview else s.brake / 255.0) * 100.0) if (trace or s.is_race_on) else 0
        accel_pct = round((trace[-1].accel if preview else s.accel / 255.0) * 100.0) if (trace or s.is_race_on) else 0
        lock_alert = (max(s.front_lock_l, s.front_lock_r) > 0.12) and not preview
        spin_alert = (max(s.rear_slip_l, s.rear_slip_r) > 0.15) and not preview
        overheat = s.max_tire_temp_f > 230.0 and not preview

        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(self.width() / self.base_w, self.height() / self.base_h)
            w, h = float(self.base_w), float(self.base_h)
            self._draw_backdrop(p, w, h, 10.0)

            top_y = 14.0
            bot_y = h - 22.0
            bar_h = bot_y - top_y

            def draw_bar_col(x: float, pct: int, color: QColor, alert_text: str, alert_col: QColor):
                bw = 18.0
                bx = x + 16.0
                if alert_text:
                    p.setPen(Qt.NoPen)
                    p.setBrush(alert_col)
                    p.drawRoundedRect(QRectF(x + 2, 2, 46, 12), 4, 4)
                    f = QFont(p.font())
                    f.setPixelSize(8)
                    f.setBold(True)
                    p.setFont(f)
                    p.setPen(QColor("#0B0F16"))
                    p.drawText(QRectF(x + 2, 2, 46, 12), Qt.AlignCenter, alert_text)
                p.setPen(QPen(alert_col, 1.5) if alert_text else QPen(QColor(255, 255, 255, 36), 1.0))
                p.setBrush(QColor(28, 35, 46, 210))
                p.drawRoundedRect(QRectF(bx, top_y, bw, bar_h), 4.0, 4.0)
                if pct > 0:
                    fh = bar_h * min(1.0, max(0.0, pct / 100.0))
                    p.setPen(Qt.NoPen)
                    p.setBrush(color)
                    p.drawRoundedRect(QRectF(bx + 1.5, bot_y - fh, bw - 3.0, fh), 3.0, 3.0)
                f = QFont(p.font())
                f.setPixelSize(13)
                f.setBold(True)
                p.setFont(f)
                p.setPen(color if pct > 0 else _MUTED)
                p.drawText(QRectF(x, bot_y + 2, 50, 18), Qt.AlignCenter, f"{pct}%")

            draw_bar_col(6.0, brake_pct, _RED, "LOCK" if lock_alert else "", _RED)
            draw_bar_col(w - 56.0, accel_pct, _GREEN, "SPIN" if spin_alert else "", _AMBER)

            # Center scrolling trace area (4 seconds)
            tx, ty, tw, th = 62.0, top_y, w - 124.0, bar_h
            p.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
            p.setBrush(QColor(8, 12, 18, 140))
            p.drawRoundedRect(QRectF(tx, ty, tw, th), 5.0, 5.0)

            f_tick = QFont(p.font())
            f_tick.setPixelSize(8)
            f_tick.setBold(False)
            p.setFont(f_tick)
            for frac, lbl in ((0.25, ""), (0.50, "50"), (0.75, "75")):
                gy = ty + th * (1.0 - frac)
                p.setPen(QPen(QColor(255, 255, 255, 42 if lbl else 22), 1.0, Qt.DashLine))
                p.drawLine(QPointF(tx + 2, gy), QPointF(tx + tw - 2, gy))
                if lbl:
                    p.setPen(QColor(220, 228, 238, 125))
                    p.drawText(QRectF(tx + tw - 20, gy - 11, 18, 10), Qt.AlignRight | Qt.AlignVCenter, lbl)

            if trace:
                t_end = trace[-1].t
                win_s = 4.0
                for key, color, width, alpha in (
                    ("accel", _GREEN, 2.2, 34),
                    ("brake", _RED, 2.5, 48),
                ):
                    line_path = QPainterPath()
                    fill_path = QPainterPath()
                    started = False
                    first_x = tx
                    last_x = tx
                    for pt in trace:
                        dt = t_end - pt.t
                        if dt > win_s:
                            continue
                        px = tx + tw * (1.0 - dt / win_s)
                        val = max(0.0, min(1.0, getattr(pt, key)))
                        py = ty + th * (1.0 - val)
                        if not started:
                            line_path.moveTo(px, py)
                            fill_path.moveTo(px, ty + th)
                            fill_path.lineTo(px, py)
                            first_x = px
                            started = True
                        else:
                            line_path.lineTo(px, py)
                            fill_path.lineTo(px, py)
                        last_x = px
                    if started:
                        p.save()
                        p.setClipRect(QRectF(tx + 1, ty + 1, tw - 2, th - 2))
                        fill_path.lineTo(last_x, ty + th)
                        fill_path.lineTo(first_x, ty + th)
                        fill_path.closeSubpath()
                        fc = QColor(color)
                        fc.setAlpha(alpha)
                        p.fillPath(fill_path, fc)
                        p.setPen(QPen(color, width))
                        p.drawPath(line_path)
                        p.restore()

            if overheat:
                temp_c = (s.max_tire_temp_f - 32.0) / 1.8
                badge = QRectF(tx + tw - 54, ty + 3, 50, 14)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(248, 81, 73, 215))
                p.drawRoundedRect(badge, 4, 4)
                f_oh = QFont(p.font())
                f_oh.setPixelSize(9)
                f_oh.setBold(True)
                p.setFont(f_oh)
                p.setPen(QColor("#FFF"))
                p.drawText(badge, Qt.AlignCenter, f"{temp_c:.0f}°C")


class HUDOverlayController(QObject):
    """Manage visibility, polling rate, drag-lock state, and persistence for both HUDs."""

    def __init__(
        self,
        settings: Settings,
        engine: RuntimeEngine,
        on_position_saved: Callable[[], None] | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.settings = settings
        self.engine = engine
        self._on_position_saved = on_position_saved
        self._drag_mode = False
        self.delta_hud = MirrorDeltaShiftHUD(on_moved=self._delta_moved)
        self.pedal_hud = PedalTraceHUD(on_moved=self._pedal_moved)
        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._tick)
        self.apply_settings()
        self._timer.start()

    @property
    def drag_mode(self) -> bool:
        return self._drag_mode

    def _delta_moved(self, x: float, y: float) -> None:
        self.settings.hud_delta_x = round(x, 4)
        self.settings.hud_delta_y = round(y, 4)
        if self._on_position_saved is not None:
            self._on_position_saved()

    def _pedal_moved(self, x: float, y: float) -> None:
        self.settings.hud_pedal_x = round(x, 4)
        self.settings.hud_pedal_y = round(y, 4)
        if self._on_position_saved is not None:
            self._on_position_saved()

    def apply_settings(self) -> None:
        s = self.settings
        self.delta_hud.apply_scale_and_opacity(s.hud_scale, s.hud_opacity)
        self.delta_hud.place_normalized(s.hud_delta_x, s.hud_delta_y)
        self.pedal_hud.apply_scale_and_opacity(s.hud_scale, s.hud_opacity)
        self.pedal_hud.place_normalized(s.hud_pedal_x, s.hud_pedal_y)
        self._tick()

    def toggle_enabled(self) -> bool:
        self.settings.hud_enabled = not self.settings.hud_enabled
        if not self.settings.hud_enabled and self._drag_mode:
            self.set_drag_mode(False)
        if self._on_position_saved is not None:
            self._on_position_saved()
        self._tick()
        return self.settings.hud_enabled

    def set_drag_mode(self, unlocked: bool) -> None:
        self._drag_mode = bool(unlocked)
        if self._drag_mode and not self.settings.hud_enabled:
            self.settings.hud_enabled = True
        self.delta_hud.set_drag_mode(self._drag_mode)
        self.pedal_hud.set_drag_mode(self._drag_mode)
        self._tick()

    def reset_positions(self) -> None:
        self.settings.hud_delta_x = 0.50
        self.settings.hud_delta_y = 0.132
        self.settings.hud_pedal_x = 0.50
        self.settings.hud_pedal_y = 0.785
        self.apply_settings()
        if self._on_position_saved is not None:
            self._on_position_saved()

    def _tick(self) -> None:
        snap = self.engine.get_snapshot()
        s = self.settings
        show_any = bool(s.hud_enabled) and (
            self._drag_mode or not s.hud_auto_hide or snap.is_race_on
        )
        show_delta = show_any and bool(s.hud_show_delta_shift)
        show_pedal = show_any and bool(s.hud_show_pedal_trace)

        for widget, visible in ((self.delta_hud, show_delta), (self.pedal_hud, show_pedal)):
            if visible:
                widget.set_snapshot(snap)
                if not widget.isVisible():
                    widget.show()
            else:
                if widget.isVisible():
                    widget.hide()

        want_ms = 25 if (show_any and (snap.is_race_on or self._drag_mode)) else 300
        if self._timer.interval() != want_ms:
            self._timer.setInterval(want_ms)

    def shutdown(self) -> None:
        self._timer.stop()
        for w in (self.delta_hud, self.pedal_hud):
            w.hide()
            w.close()
