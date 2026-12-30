"""Tests for multi-slot global hotkeys and offscreen Qt rendering of HUD & Coach UI."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from modules.config.settings import Settings
from modules.engine import LiveSnapshot, TracePoint
from modules.gui import MainWindow
from modules.gui.coach_widget import CoachTabWidget
from modules.gui.hotkey import WM_HOTKEY, GlobalHotkeyFilter
from modules.gui.hud_overlay import MirrorDeltaShiftHUD, PedalTraceHUD
from modules.telemetry.session_analyzer import (
    CornerDef,
    CornerLapMetrics,
    CornerTrace,
    LapSummary,
    MistakePoint,
    SessionReport,
)


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_multi_slot_hotkey_dispatch(monkeypatch):
    _qapp()
    registered = []
    unregistered = []

    class FakeUser32:
        def RegisterHotKey(self, hwnd, hid, mods, vk):
            registered.append((hid, mods, vk))
            return 1

        def UnregisterHotKey(self, hwnd, hid):
            unregistered.append(hid)
            return 1

    monkeypatch.setattr(ctypes, "windll", type("W", (), {"user32": FakeUser32()})())
    monkeypatch.setattr(GlobalHotkeyFilter, "supported", staticmethod(lambda: True))

    calls = []
    filt = GlobalHotkeyFilter(lambda: calls.append("f9"))
    assert filt.register_slot("default", 1234, "F9", lambda: calls.append("f9")) is True
    assert filt.register_slot("hud", 1234, "F10", lambda: calls.append("f10")) is True
    assert len(registered) == 2
    assert registered[0][0] != registered[1][0]

    for hid, expected in ((registered[0][0], "f9"), (registered[1][0], "f10")):
        msg = wintypes.MSG()
        msg.hWnd = 1234
        msg.message = WM_HOTKEY
        msg.wParam = hid
        handled, _ = filt.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg))
        assert handled is True
        assert calls[-1] == expected

    filt.unregister()
    assert set(unregistered) == {registered[0][0], registered[1][0]}


def test_hud_coach_and_main_window_offscreen_render():
    _qapp()
    trace = [
        TracePoint(t=i * 0.05, accel=min(1.0, max(0.0, i / 40 - 0.5)),
                   brake=max(0.0, 0.8 - i / 35), steer=0.2, macro=0.1, micro=0.2)
        for i in range(60)
    ]
    snap = LiveSnapshot(
        is_race_on=True, speed_kmh=148.0, gear=3, rpm=7100.0, max_rpm=8500.0,
        shift_optimal_rpm=7300.0, shift_cue_active=True,
        accel=180, brake=120, front_lock_l=0.4, rear_slip_r=0.3,
        max_tire_temp_f=238.0, delta_has_ref=True, delta_s=-0.24,
        ref_lap_time_s=91.64, active_car_ordinal=3919, car_profile_custom=True,
        trace=trace,
    )

    delta_hud = MirrorDeltaShiftHUD()
    delta_hud.set_snapshot(snap)
    delta_hud.set_drag_mode(True)
    assert not delta_hud.grab().isNull()
    delta_hud.set_drag_mode(False)
    assert not delta_hud.grab().isNull()
    delta_hud.close()

    pedal_hud = PedalTraceHUD()
    pedal_hud.set_snapshot(snap)
    assert not pedal_hud.grab().isNull()
    pedal_hud.close()

    # Coach tab with synthetic report
    grid = [float(-180 + i * 5) for i in range(73)]
    tr = CornerTrace(grid, [120.0] * 73, [40.0] * 73, [60.0] * 73, [25.0] * 73, [215.0] * 73)
    rep = SessionReport(
        csv_path="dummy.csv", car_ordinal=3919, track_ordinal=251,
        laps=[
            LapSummary(1, 92.7, 142.0, 240.0, 12.0, 225.0, 2.0, 3.0, 1.5, 4.0, 0.5, 0, True),
            LapSummary(2, 91.6, 144.0, 244.0, 18.0, 238.0, 2.2, 2.0, 1.0, 6.0, 0.4, 1, False),
        ],
        best_lap_num=1, best_lap_time_s=92.7, theoretical_best_s=91.9, potential_gain_s=0.8,
        total_rewinds=1, avg_brake_jitter_pct=0.45, peak_tire_temp_f=238.0,
        track_xy=[(0.0, 0.0), (100.0, 0.0), (120.0, 80.0), (20.0, 100.0), (0.0, 0.0)],
        corners=[CornerDef(1, "C1", 200.0, 25.0, 100.0, 0.0, "RIGHT", 180.0, 95.0, 3)],
        corner_metrics={
            (1, 1): CornerLapMetrics(1, 1, 8.0, 0.0, 180.0, 95.0, 150.0, -90.0, 75.0, 5, 2, 0, 0, 0, 220.0, tr),
            (2, 1): CornerLapMetrics(2, 1, 8.6, 0.6, 184.0, 88.0, 146.0, -78.0, 82.0, 12, 4, 2, 1, 0, 238.0, tr),
        },
        mistakes=[MistakePoint(100.0, 0.0, "rewind", 2, 40.0, 10.0, "倒带")],
        insights=["测试诊断结果"],
    )
    fake_engine = Mock()
    fake_engine.get_snapshot.return_value = snap
    fake_engine.recent_sessions.return_value = []
    coach = CoachTabWidget(fake_engine)
    coach.apply_report(rep)
    coach.resize(960, 620)
    assert not coach.grab().isNull()
    coach.close()

    # MainWindow offscreen smoke check (4 tabs including Coach + HUD controller)
    win = MainWindow(Settings(hud_enabled=False), fake_engine)
    assert win.tabs.count() == 4
    win.refresh_from_snapshot(snap)
    win.shutdown()


def test_dualsense_player_led_report_offsets():
    import zlib
    from modules.dualsense.hid_transport import _BT, _BT_CRC_SEED, _USB, _led_report

    usb = _led_report(_USB, 0x07)
    assert len(usb) == 64
    assert usb[0] == 0x02
    assert usb[1] == 0x00  # valid_flag0 untouched so audio haptics/triggers stay intact
    assert usb[2] == 0x10  # DS_OUTPUT_VALID_FLAG1_PLAYER_INDICATOR_CONTROL_ENABLE
    assert usb[44] == (0x07 | 0x20)

    bt = _led_report(_BT, 0x1F)
    assert len(bt) == 78
    assert bt[:2] == b"\x31\x02"
    assert bt[2] == 0x00
    assert bt[3] == 0x10
    assert bt[45] == (0x1F | 0x20)
    assert bt[74:] == zlib.crc32(bt[:74], _BT_CRC_SEED).to_bytes(4, "little")


def test_shift_led_mask_progression():
    from modules.engine.runtime import _shift_led_mask

    assert _shift_led_mask(5000, 7500, 3, False, 0.0) == 0x00
    assert _shift_led_mask(6000, 7500, 3, False, 0.0) == 0x01
    assert _shift_led_mask(6450, 7500, 3, False, 0.0) == 0x03
    assert _shift_led_mask(6750, 7500, 3, False, 0.0) == 0x07
    assert _shift_led_mask(7050, 7500, 3, False, 0.0) == 0x0F
    assert _shift_led_mask(7350, 7500, 3, False, 0.0) == 0x1F
    assert _shift_led_mask(7000, 7500, 3, True, 0.0) == 0x1F
    assert _shift_led_mask(7000, 7500, 3, True, 0.1) == 0x00
    assert _shift_led_mask(7400, 7500, 0, False, 0.0) == 0x00

