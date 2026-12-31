"""主窗口与用户操作。"""
import ctypes
import logging
import math
import sys
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QEvent, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QSlider, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from lang import t
from modules.config import Settings, paths, preferences, profiles
from modules.config.settings import PRESET_META, VALID_L2_MODES, apply_preset
from steam_launch import build_steam_launch_option
from modules.dualsense.hid_transport import enumerate_dualsenses
from modules.dualsense.vcm_audio import list_audio_devices
from modules.engine import LiveSnapshot, RuntimeEngine
from .coach_widget import CoachTabWidget
from .dashboard_widgets import (
    AMBER, BLUE, GREEN, MUTED, PURPLE, RED, DynoShiftWidget, FeedbackMonitorWidget,
    FourWheelGripWidget, InputTraceWidget,
)
from .hotkey import GlobalHotkeyFilter, parse_hotkey
from .hud_overlay import HUDOverlayController

log = logging.getLogger(__name__)
_STYLE = """
QWidget { background:#0E1117; color:#E6EDF3; font-size:13px; }
QLabel, QCheckBox { background:transparent; }
QGroupBox { background:#161B22; border:1px solid #262D3A; border-radius:9px;
            margin-top:10px; padding:16px 8px 7px; font-weight:600; }
QGroupBox::title { subcontrol-origin:margin; left:12px; color:#58A6FF; padding:0 5px; }
QPushButton, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    border:1px solid #303B4C; border-radius:6px; background:#1C2430; padding:6px 9px; }
QPushButton:hover { border-color:#58A6FF; background:#243348; }
QPushButton:checked { border-color:#58A6FF; color:#91C7FF; background:#142D48; }
QPushButton:disabled, QSlider:disabled { color:#687483; }
QTabWidget::pane, QScrollArea { border:0; }
QTabBar::tab { font-size:14px; padding:9px 20px; color:#8B949E; border-bottom:2px solid transparent; }
QTabBar::tab:selected { color:#E6EDF3; border-bottom-color:#58A6FF; }
QSlider::groove:horizontal { height:5px; border-radius:2px; background:#303B4C; }
QSlider::sub-page:horizontal { background:#58A6FF; border-radius:2px; }
QSlider::handle:horizontal { width:14px; margin:-5px 0; background:#E6EDF3; border-radius:7px; }
QTableWidget, QMenu, QComboBox QAbstractItemView { border:1px solid #262D3A; background:#161B22;
    selection-background-color:#203A55; }
QHeaderView::section { background:#202936; border:none; padding:6px; color:#AAB8C9; }
QMenu::item { padding:7px 24px; }
QMenu::item:selected { background:#203A55; }
QToolTip { background:#202936; color:#E6EDF3; border:1px solid #42526A; }
"""


def _button(key, callback, checkable=False):
    button = QPushButton(t(key))
    button.setCheckable(checkable)
    button.clicked.connect(lambda: callback())
    return button


def _row(*widgets):
    row = QHBoxLayout()
    for widget in widgets:
        row.addWidget(widget)
    return row


def _duration(seconds):
    return f"{int(seconds) // 60:02}:{int(seconds) % 60:02}"


def _number(value, low, high, step):
    box = QSpinBox() if isinstance(value, int) else QDoubleSpinBox()
    box.setRange(low, high)
    box.setSingleStep(step)
    box.setValue(value)
    return box


def _group(layout, title, kind=QVBoxLayout):
    box = QGroupBox(t(title))
    layout.addWidget(box)
    return kind(box)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, engine: RuntimeEngine):
        super().__init__()
        self.settings, self.engine = settings, engine
        self.tray = None
        self.hotkey = GlobalHotkeyFilter(self.toggle_feedback)
        self._force_quit = self._notified = self._recording = False
        self._devices_loaded = False
        self._replay_file = ""
        self._seen_revision = -1
        self._tuning = {}
        self._system = {}
        self._presets = []
        self.setWindowTitle(t("Forza Motorsport DualSense v2"))
        self.resize(1120, 740)
        self.setMinimumSize(920, 620)
        self.setStyleSheet(_STYLE)
        self.save_timer = QTimer(self, singleShot=True, interval=300)
        self.save_timer.timeout.connect(self._save)
        self.hud = HUDOverlayController(settings, engine, on_position_saved=self._save_globals_only)
        body = QWidget()
        self.setCentralWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(14, 12, 14, 10)
        self.badges = [QLabel() for _ in range(5)]
        self.arm = _button("", self.toggle_feedback)
        self.strip = QGridLayout()
        self._wrapped = None
        for i, badge in enumerate(self.badges[:4]):
            self.strip.addWidget(badge, 0, i)
        layout.addLayout(self.strip)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self._dashboard_page = self._dashboard()
        self._coach_tab = CoachTabWidget(engine, status_cb=lambda msg: self.statusBar().showMessage(msg, 6000))
        self.tabs.addTab(self._coach_tab, t("Coach"))
        self._tuning_page = self._scroll("Tuning")
        self._build_tuning(self._tuning_page)
        self._system_page = self._scroll("Recorder & System")
        self._build_system(self._system_page)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._sync_tuning()
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self._poll)
        self.timer.start()
        self.refresh_from_snapshot(engine.get_snapshot())

    def _scroll(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        scroll.setWidget(page)
        self.tabs.addTab(scroll, t(title))
        layout = QVBoxLayout(page)
        layout.setAlignment(Qt.AlignTop)
        return layout

    def _preset_row(self, cards=False):
        row = QHBoxLayout()
        for key, meta in PRESET_META.items():
            button = _button(meta["label_key"], lambda k=key: self.select_preset(k), True)
            button.setToolTip(t(meta["desc_key"]))
            if cards:
                button.setText("")
                button.setMinimumHeight(108)
                content = QVBoxLayout(button)
                for field in ("label_key", "desc_key"):
                    label = QLabel(t(meta[field]))
                    label.setWordWrap(True)
                    label.setAttribute(Qt.WA_TransparentForMouseEvents)
                    label.setStyleSheet("font-weight:600" if field == "label_key" else "color:#AAB8C9")
                    content.addWidget(label)
            self._presets.append((key, button))
            row.addWidget(button, 1)
        return row

    def _dashboard(self):
        page = QWidget()
        self.tabs.addTab(page, t("Dashboard"))
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 9, 0, 0)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.panels = [InputTraceWidget(), FourWheelGripWidget(),
                       FeedbackMonitorWidget(), DynoShiftWidget()]
        for i, widget in enumerate(self.panels):
            grid.addWidget(widget, i // 2, i % 2)
        layout.addLayout(grid, 1)
        layout.addLayout(self._preset_row())
        self.play = _button("Play", self._play)
        self.stop = _button("Stop", self.engine.stop_replay)
        self.progress = QSlider(Qt.Horizontal)
        self.progress.setRange(0, 1000)
        self.progress.setTracking(False)
        self.progress.valueChanged.connect(lambda v: self.engine.seek_replay(v / 1000))
        self.speed = QComboBox()
        for speed in (.5, 1., 1.5, 2.):
            self.speed.addItem(f"{speed}x", speed)
        self.speed.setCurrentIndex(1)
        self.speed.currentIndexChanged.connect(lambda: self.engine.set_replay_speed(self.speed.currentData()))
        self._hud_btn = _button(f"HUD ({self.settings.hotkey_hud_toggle})", self.toggle_hud, True)
        self._hud_btn.setChecked(self.settings.hud_enabled)
        self._hud_drag_btn = _button("Drag HUD", self.toggle_hud_drag, True)
        layout.addLayout(_row(QLabel(t("Offline CSV Replay")), _button("Pick CSV...", self.pick_csv),
                              self.play, self.stop, self.progress, QLabel(t("Speed")), self.speed,
                              self._hud_btn, self._hud_drag_btn))
        return page

    def pick_csv(self, seed=False):
        path, _ = QFileDialog.getOpenFileName(self, t("Pick CSV..."), str(self.engine.recordings_dir()),
                                              "CSV (*.csv)")
        if path:
            if seed:
                try:
                    count = self.engine.seed_dyno_from_csv(path)
                    self.statusBar().showMessage(f'{t("Samples")}  {count}', 5000)
                except Exception as exc:
                    self._error(exc)
            else:
                self.start_replay(path)

    def start_replay(self, path):
        try:
            if not self.engine.start_replay(path, speed=self.speed.currentData()):
                self._error(f'{t("Rows")}  0 · {path}')
                return
        except Exception as exc:
            self._error(exc)
            return
        self._replay_file = str(path)
        self.tabs.setCurrentIndex(0)
        self._poll()

    def _play(self):
        s = self.engine.get_snapshot()
        if not s.replay_active:
            if self._replay_file:
                self.start_replay(self._replay_file)
            else:
                self.pick_csv()
        else:
            if s.replay_progress >= 1:
                self.engine.seek_replay(0)
                self.engine.set_replay_paused(False)
            else:
                self.engine.set_replay_paused(not s.replay_paused)

    def _build_tuning(self, layout):
        car_bar = _group(layout, "Per-Car Auto-Profile", QHBoxLayout)
        self._auto_car_chk = QCheckBox(t("Auto-remember tuning per car"))
        self._auto_car_chk.setChecked(self.settings.auto_car_profiles)
        self._auto_car_chk.toggled.connect(self._toggle_auto_car)
        self._car_profile_lbl = QLabel(t("No car detected (edits save to global default)"))
        self._car_profile_lbl.setStyleSheet("color:#AAB8C9")
        car_bar.addWidget(self._auto_car_chk)
        car_bar.addWidget(self._car_profile_lbl, 1)
        car_bar.addWidget(_button("Reset Car to Default", self._reset_car_profile))
        layout.addLayout(self._preset_row(True))
        modes = _group(layout, "L2 Anti-Bounce Strategy", QHBoxLayout)
        self._modes = {}
        for key, name in zip(VALID_L2_MODES, ("Micro HF Anti-Bounce", "Pure VCM (Zero L2)", "Classic ABS Pulse")):
            button = _button(name, lambda k=key: self._set_mode(k), True)
            self._modes[key] = button
            modes.addWidget(button)
        master = _group(layout, "Master Controls", QGridLayout)
        self._percent = {}
        for i, (key, name) in enumerate((
                ("macro_gain", "Macro Gain (Curbs / Impacts / Shifts)"),
                ("micro_gain", "Micro Gain (Road / Tire Scrub)"),
                ("brake_feedback_gain", "L2 Brake Lockup Warning"),
                ("throttle_shift_gain", "R2 Traction & Shift Cue"))):
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 200)
            self._tuning[key] = slider
            self._percent[key] = QLabel()
            self._percent[key].setMinimumWidth(48)
            master.addWidget(QLabel(t(name)), i, 0)
            master.addWidget(slider, i, 1)
            master.addWidget(self._percent[key], i, 2)
            slider.valueChanged.connect(lambda v, k=key: self._tune(k, v / 100))
        tests = _group(layout, "Desk Quick Test", QHBoxLayout)
        for kind, label in (("macro", "Test Macro"), ("micro", "Test Micro"),
                            ("shift_cue", "Test Shift Cue"), ("l2_micro", "Test L2 Micro")):
            tests.addWidget(_button(label, lambda k=kind: self.engine.test_effect(k)))
        drawer = QWidget()
        drawer.hide()
        toggle = QPushButton(t("Advanced Fine-Tuning"))
        toggle.setCheckable(True)
        toggle.toggled.connect(drawer.setVisible)
        layout.addLayout(_row(toggle, _button("Reset Defaults", self._reset)))
        layout.addWidget(drawer)
        fine = QVBoxLayout(drawer)
        columns = QHBoxLayout()
        fine.addLayout(columns)
        triggers = _group(columns, "L2 / R2", QFormLayout)
        vcm = _group(columns, "VCM / RPM", QFormLayout)
        for key, name, low, high, step in (
                ("l2_base_resistance", "L2 Base Resistance", 0, 8, 1),
                ("l2_max_amp", "L2 Max Amp (Anti-Bounce Cap)", 1, 8, 1),
                ("l2_prelock_start", "L2 Pre-Lockup Start", .01, 2.99, .01),
                ("l2_lock_start", "L2 Lockup Start", .02, 3, .01),
                ("l2_freq_prelock", "L2 Pre-Lockup Freq (Hz)", 1, 255, 1),
                ("l2_freq_lock", "L2 Lockup Freq (Hz)", 1, 255, 1),
                ("r2_max_amp", "R2 Max Amp", 1, 8, 1),
                ("r2_slip_start", "R2 Slip Start", .01, 3, .01),
                ("r2_oversteer_start", "R2 Oversteer Start", .01, 1, .01),
                ("vcm_curb_gain", "Curb Gain", 0, 2, .05),
                ("vcm_suspension_gain", "Suspension Impact Gain", 0, 2, .05),
                ("vcm_shift_thump_gain", "Shift Thump Gain", 0, 2, .05),
                ("vcm_surface_gain", "Surface Texture Gain", 0, 2, .05),
                ("vcm_tire_scrub_gain", "Tire Scrub Gain", 0, 2, .05),
                ("vcm_engine_gain", "Engine Micro Harmonic", 0, 1, .01),
                ("shift_lead_ms", "Shift Lead Time (ms)", 0, 500, 5),
                ("shift_cue_gain", "Shift Cue Gain", 0, 2, .05),
                ("shift_speaker_volume", "Speaker Beep Volume", 0, 1, .05),
                ("shift_min_gear", "Min Shift Gear", 1, 10, 1)):
            box = _number(getattr(self.settings, key), low, high, step)
            self._tuning[key] = box
            box.valueChanged.connect(lambda v, k=key: self._tune(k, v))
            form = triggers if key.startswith(("l2_", "r2_")) else vcm
            form.addRow(t(name), box)
        for form, key, name in (
                (triggers, "enable_r2_traction", "Enable R2 Traction Warning"),
                (triggers, "r2_shift_tap", "R2 Shift Tap"),
                (vcm, "enable_vcm_audio", "Enable VCM 4ch Audio"),
                (vcm, "vcm_fallback_hid_rumble", "HID Rumble Fallback"),
                (vcm, "enable_shift_cue", "Enable Optimal Shift Cue"),
                (vcm, "enable_shift_speaker_beep", "Enable Controller Speaker Shift Beep")):
            check = QCheckBox(t(name))
            check.toggled.connect(lambda v, k=key: self._tune(k, v))
            self._tuning[key] = check
            form.addRow(check)
        bar = _group(fine, "Profiles", QHBoxLayout)
        self.profile = QComboBox()
        bar.addWidget(self.profile, 1)
        for name in ("Save As", "Load", "Delete"):
            bar.addWidget(_button(name, lambda n=name: self._profile_action(n)))
        self._reload_profiles()

    def _reload_profiles(self):
        store = profiles.load_store()
        self.profile.clear()
        self.profile.addItems(profiles.list_names(store))
        self.profile.setCurrentText(store["active"])

    def _profile_action(self, action):
        name = self.profile.currentText()
        if action == "Save As":
            name, ok = QInputDialog.getText(self, t(action), t("Profile Name"))
            if not ok or not name.strip():
                return
            self.save_timer.stop()
            profiles.save_as(name, self.settings)
            self._save()
        else:
            self._flush()
            if action == "Delete":
                if name == preferences.DEFAULT_PROFILE_NAME:
                    return
                if QMessageBox.question(self, t(action), f'{t(action)} “{name}”?') != QMessageBox.Yes:
                    return
                active = profiles.load_store()["active"]
                if profiles.delete(name) and active == name:
                    preferences.load(self.settings)
            else:
                profiles.apply(name, self.settings)
            self.engine.apply_settings_live()
            self._sync_tuning()
        self._reload_profiles()

    def _sync_tuning(self):
        for key, button in self._presets:
            button.setChecked(key == self.settings.preset_name)
        for key, button in self._modes.items():
            button.setChecked(key == self.settings.l2_mode)
        for key, box in self._tuning.items():
            value = getattr(self.settings, key)
            with QSignalBlocker(box):
                if key in self._percent:
                    self._percent[key].setText(f"{value:.0%}")
                    box.setValue(round(value * 100))
                elif isinstance(box, QCheckBox):
                    box.setChecked(value)
                else:
                    box.setValue(value)

    def _tune(self, key, value):
        if key in self._percent:
            self._percent[key].setText(f"{value:.0%}")
        setattr(self.settings, key, value)
        if self.settings.l2_prelock_start >= self.settings.l2_lock_start:
            if key == "l2_lock_start":
                self.settings.l2_prelock_start = round(value - .01, 2)
            else:
                self.settings.l2_lock_start = round(self.settings.l2_prelock_start + .01, 2)
            self._sync_tuning()
        self.save_timer.start()

    def _set_mode(self, mode):
        self._tune("l2_mode", mode)
        self._sync_tuning()

    def select_preset(self, name):
        if apply_preset(self.settings, name):
            self._sync_tuning()
            self._save()
            self._poll()

    def _reset(self):
        self.save_timer.stop()
        self.engine.reset_defaults()
        self._sync_tuning()
        self._poll()

    def _flush(self):
        if self.save_timer.isActive():
            self._save()

    def _toggle_auto_car(self, enabled: bool):
        self.settings.auto_car_profiles = bool(enabled)
        self._save_globals_only()
        self._update_car_profile_label(self.engine.get_snapshot())

    def _reset_car_profile(self):
        self.save_timer.stop()
        self.engine.reset_active_car_profile()
        self._sync_tuning()
        self._poll()

    def _update_car_profile_label(self, s: LiveSnapshot):
        if not hasattr(self, "_car_profile_lbl"):
            return
        if s.active_car_ordinal > 0:
            if not self.settings.auto_car_profiles:
                txt = f'{t("Current Car")}: #{s.active_car_ordinal}（已关闭独立记忆）'
                col = MUTED
            elif s.car_profile_custom:
                txt = f'{t("Current Car")}: #{s.active_car_ordinal}（{t("Custom override")}）'
                col = GREEN
            else:
                txt = f'{t("Current Car")}: #{s.active_car_ordinal}（{t("Using default")}）'
                col = BLUE
        else:
            txt = t("No car detected (edits save to global default)")
            col = MUTED
        if self._car_profile_lbl.text() != txt:
            self._car_profile_lbl.setText(txt)
            self._car_profile_lbl.setStyleSheet(f"color:{col}")

    def _save_globals_only(self):
        preferences.save(self.settings)

    def _save(self):
        self.save_timer.stop()
        self.engine.save_tuning_for_active_car()
        self.engine.apply_settings_live()
        self._update_car_profile_label(self.engine.get_snapshot())

    def _field(self, form, key, name, *args):
        value = getattr(self.settings, key)
        if isinstance(value, bool):
            widget = QCheckBox(t(name))
            widget.setChecked(value)
            form.addRow(widget)
        else:
            if isinstance(value, (float, int)):
                widget = _number(value, *args)
            elif args:
                widget = QComboBox()
                for text, data in args:
                    widget.addItem(text, data)
                widget.setCurrentIndex(max(0, widget.findData(value)))
            else:
                widget = QLineEdit(", ".join(value) if isinstance(value, list) else value)
            form.addRow(t(name), widget)
        self._system[key] = widget
        return widget

    def _build_system(self, layout):
        rec = _group(layout, "Telemetry Auto-Recorder", QFormLayout)
        self._field(rec, "auto_record", "Auto-record when racing")
        self.folder = QLineEdit(self.settings.recordings_dir)
        self.folder.setPlaceholderText(str(self.engine.recordings_dir()))
        self._system["recordings_dir"] = self.folder
        rec.addRow(t("Recordings Folder"), _row(self.folder, _button("Browse...", self._browse),
                                              _button("Open Folder", lambda: self.open_recordings(True))))
        self._field(rec, "record_min_seconds", "Min Session Seconds", 0, 3600, 1)
        sessions = _group(layout, "Recent Sessions")
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([t(k) for k in
            ("Date", "Car", "Track", "Laps", "Duration", "Rows", "Action")])
        self.table.setMinimumHeight(175)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        sessions.addWidget(self.table)
        sys = _group(layout, "System & Hotkey", QFormLayout)
        self.key_input = QLineEdit(self.settings.hotkey_toggle)
        sys.addRow(t("Global Toggle Hotkey"), _row(self.key_input, _button("Apply Hotkey", self._apply_key)))
        self.hud_key_input = QLineEdit(self.settings.hotkey_hud_toggle)
        sys.addRow(t("Global HUD Toggle Hotkey"), _row(self.hud_key_input, _button("Apply Hotkey", self._apply_hud_key)))
        for key, label in (("start_minimized", "Start minimized to tray"),
                           ("auto_arm_on_game", "Auto-arm when game launches"),
                           ("enable_reconnect", "Auto-reconnect controller"),
                           ("enable_startup_pulse", "Startup pulse test")):
            self._field(sys, key, label)
        self._field(sys, "language", "Language", ("中文", "zh"), ("English", "en"))
        sys.addRow(QLabel(t("Restart app to apply language change.")))
        self._steam_opt_input = QLineEdit(build_steam_launch_option(paths.ROOT))
        self._steam_opt_input.setReadOnly(True)
        sys.addRow(t("Steam Launch Option"), _row(
            self._steam_opt_input,
            _button("Copy Steam Launch Option", self._copy_steam_launch_option),
        ))
        hud_box = _group(layout, "In-Game HUD Overlay", QFormLayout)
        for key, label in (
                ("hud_enabled", "Enable HUD Overlay"),
                ("hud_auto_hide", "Auto-hide HUD outside racing"),
                ("hud_show_delta_shift", "Show mirror delta & shift lights"),
                ("hud_show_pedal_trace", "Show car-body pedal trace")):
            self._field(hud_box, key, label)
        self._field(hud_box, "hud_opacity", "HUD Opacity", 0.25, 1.0, 0.05)
        self._field(hud_box, "hud_scale", "HUD Scale", 0.7, 1.5, 0.05)
        self._hud_sys_drag_btn = _button("Unlock HUD Drag", self.toggle_hud_drag, True)
        hud_box.addRow(_row(self._hud_sys_drag_btn, _button("Reset HUD Position", self.hud.reset_positions)))
        udp = _group(layout, "UDP & Forwarding", QFormLayout)
        self._field(udp, "udp_port", "UDP Listen Port", 1, 65535, 1)
        self._field(udp, "packet_format", "Packet Format", ("dash", "dash"), ("sled", "sled"))
        self._field(udp, "udp_forward_enabled", "Enable UDP Forwarding")
        self._field(udp, "udp_forward_targets", "Forward Targets (comma-separated)")
        devices = _group(layout, "Devices & Dyno Cache", QFormLayout)
        for key, label in (("audio_device_name", "VCM Audio Device"),
                           ("controller_lock_serial", "Controller Lock")):
            box = self._field(devices, key, label, (t("Auto (Recommended)"), ""))
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            value = getattr(self.settings, key)
            if value:
                box.addItem(value, value)
                box.setCurrentIndex(1)
        devices.addRow(_row(_button("Refresh Devices", self.refresh_devices),
                            _button("Import CSV to Pre-Learn Dyno...", lambda: self.pick_csv(True))))
        layout.addWidget(_button("Apply System Settings", self.apply_system))

    def _tab_changed(self, index):
        widget = self.tabs.widget(index)
        if widget is self._coach_tab:
            self._coach_tab.ensure_loaded()
        elif index == 3:
            self.refresh_sessions()
            if not self._devices_loaded:
                self.refresh_devices()

    def refresh_devices(self):
        self._devices_loaded = True
        for key, enumerate_devices, field in (
                ("audio_device_name", lambda: list_audio_devices(refresh=not self.engine.vcm.running), "name"),
                ("controller_lock_serial", enumerate_dualsenses, "serial_number")):
            box = self._system[key]
            selected = box.currentData()
            try:
                names = [str(d[field]) for d in enumerate_devices() if d.get(field)]
            except Exception as exc:
                log.warning("设备枚举失败 %s", exc)
                continue
            box.clear()
            box.addItem(t("Auto (Recommended)"), "")
            for name in dict.fromkeys([*names, selected]):
                if name:
                    box.addItem(name, name)
            box.setCurrentIndex(max(0, box.findData(selected)))

    def refresh_sessions(self):
        try:
            items = self.engine.recent_sessions()
        except OSError as exc:
            self._error(exc)
            return
        self.table.setRowCount(len(items))
        for i, item in enumerate(items):
            for j, value in enumerate((item.started_at, item.car_ordinal, item.track_ordinal,
                                       item.laps, _duration(item.duration_s), item.rows)):
                cell = QTableWidgetItem(str(value))
                cell.setToolTip(str(item.path))
                self.table.setItem(i, j, cell)
            actions = QWidget()
            al = QHBoxLayout(actions)
            al.setContentsMargins(2, 2, 2, 2)
            al.setSpacing(4)
            al.addWidget(_button("Replay", lambda path=item.path: self.start_replay(path)))
            al.addWidget(_button("Review", lambda path=item.path: self.open_review(path)))
            self.table.setCellWidget(i, 6, actions)

    def open_review(self, path):
        self.tabs.setCurrentWidget(self._coach_tab)
        self._coach_tab.refresh_sessions()
        self._coach_tab.load_session(path)

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, t("Recordings Folder"),
                                                 self.folder.text() or str(self.engine.recordings_dir()))
        if path:
            self.folder.setText(path)

    def open_recordings(self, use_input=False):
        path = Path(self.folder.text().strip()) if use_input and self.folder.text().strip() else self.engine.recordings_dir()
        try:
            path.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
                self._error(path)
        except OSError as exc:
            self._error(exc)

    def register_hotkey(self, spec):
        if not self.hotkey.supported():
            log.warning("当前平台不支持全局快捷键")
            return False
        try:
            return self.hotkey.register_slot("default", int(self.winId()), spec, self.toggle_feedback)
        except (RuntimeError, TypeError, ValueError, OSError) as exc:
            log.warning("无法获取窗口句柄 %s", exc)
            return False

    def register_hud_hotkey(self, spec):
        if not self.hotkey.supported():
            log.warning("当前平台不支持全局快捷键")
            return False
        try:
            return self.hotkey.register_slot("hud", int(self.winId()), spec, self.toggle_hud)
        except (RuntimeError, TypeError, ValueError, OSError) as exc:
            log.warning("无法获取窗口句柄 %s", exc)
            return False

    def _apply_key(self):
        spec = self.key_input.text().strip()
        if not parse_hotkey(spec) or not self.register_hotkey(spec):
            self._error(f'{t("Global Toggle Hotkey")}  ×  {spec}')
            return
        self.settings.hotkey_toggle = spec
        preferences.save(self.settings)
        self._poll()

    def _apply_hud_key(self):
        spec = self.hud_key_input.text().strip()
        if not parse_hotkey(spec) or not self.register_hud_hotkey(spec):
            self._error(f'{t("Global HUD Toggle Hotkey")}  ×  {spec}')
            return
        self.settings.hotkey_hud_toggle = spec
        preferences.save(self.settings)
        self._sync_hud_controls()
        self._poll()

    def _copy_steam_launch_option(self):
        text = self._steam_opt_input.text()
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage(t("Copied Steam launch option! Paste into FM8 Properties -> General -> Launch Options."), 5000)

    def toggle_hud(self):
        self.hud.toggle_enabled()
        self._sync_hud_controls()
        self._poll()

    def toggle_hud_drag(self):
        self.hud.set_drag_mode(not self.hud.drag_mode)
        self._sync_hud_controls()
        self._poll()

    def _sync_hud_controls(self):
        with QSignalBlocker(self._hud_btn):
            self._hud_btn.setText(f"HUD ({self.settings.hotkey_hud_toggle})")
            self._hud_btn.setChecked(bool(self.settings.hud_enabled))
        with QSignalBlocker(self._hud_drag_btn):
            self._hud_drag_btn.setChecked(self.hud.drag_mode)
        if hasattr(self, "_hud_sys_drag_btn"):
            with QSignalBlocker(self._hud_sys_drag_btn):
                self._hud_sys_drag_btn.setChecked(self.hud.drag_mode)
        for key in ("hud_enabled", "hud_auto_hide", "hud_show_delta_shift", "hud_show_pedal_trace"):
            box = self._system.get(key)
            if isinstance(box, QCheckBox):
                with QSignalBlocker(box):
                    box.setChecked(bool(getattr(self.settings, key)))

    def apply_system(self):
        changes = {}
        for key, box in self._system.items():
            if isinstance(box, QCheckBox):
                value = box.isChecked()
            elif isinstance(box, QComboBox):
                value = box.currentData()
            elif isinstance(box, QLineEdit):
                value = box.text().strip()
            else:
                value = box.value()
            changes[key] = value
        targets = [v.strip() for v in changes["udp_forward_targets"].split(",") if v.strip()]
        for target in targets:
            host, _, port = target.rpartition(":")
            if not host or not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
                self._error(f'{t("Forward Targets (comma-separated)")}  ×  {target}')
                return
        changes["udp_forward_targets"] = targets
        for key, value in changes.items():
            setattr(self.settings, key, value)
        preferences.save(self.settings)
        self.engine.apply_settings_live()
        self.hud.apply_settings()
        self._sync_hud_controls()
        self.refresh_sessions()
        self.statusBar().showMessage(f'✓  {t("Apply System Settings")}', 3000)

    def _error(self, error):
        log.warning("%s", error)
        self.statusBar().showMessage(str(error), 8000)

    def toggle_feedback(self):
        self.engine.toggle_armed()
        self._poll()

    def _poll(self):
        snapshot = self.engine.get_snapshot()
        if self.isVisible() and not self.isMinimized():
            self.refresh_from_snapshot(snapshot)
        elif self.tray:
            self.tray.update(snapshot)

    def _fit_strip(self):
        # 按实际字体宽度换行，为速度和升挡提示预留空间。
        width = sum(w.sizeHint().width() for w in [*self.badges, self.arm])
        wrap = width + 5 * self.strip.horizontalSpacing() + 28 > self.width()
        if self._wrapped == wrap:
            return
        self._wrapped = wrap
        car = self.badges[4]
        for widget in (car, self.arm):
            self.strip.removeWidget(widget)
        self.strip.setColumnStretch(4, 0 if wrap else 1)
        if wrap:
            self.strip.addWidget(car, 1, 0, 1, 3)
            self.strip.addWidget(self.arm, 1, 3)
        else:
            self.strip.addWidget(car, 0, 4)
            self.strip.addWidget(self.arm, 0, 5)

    def refresh_from_snapshot(self, s: LiveSnapshot):
        if self.tray:
            self.tray.update(s)
        if s.settings_revision != self._seen_revision:
            self._seen_revision = s.settings_revision
            self._sync_tuning()
        self._update_car_profile_label(s)
        if self._recording and not s.recording:
            self._coach_tab.refresh_sessions()
            if self.tabs.currentIndex() == 3:
                self.refresh_sessions()
        self._recording = s.recording
        if self.tabs.currentIndex() == 0:
            for panel in self.panels:
                panel.set_snapshot(s)
        hid = "BT" if s.hid_transport.upper() in ("BT", "BLUETOOTH") else s.hid_transport
        audio = (f'{t("VCM 4ch")} ({s.vcm_mode})' if s.vcm_running else
                 t("HID Fallback" if s.hid_rumble_fallback else "VCM Offline"))
        udp = (t("Replay") if s.replay_active
               else f"UDP :{self.settings.udp_port} · {s.udp_hz:.0f} Hz" if s.receiving_udp
               else f"UDP :{self.settings.udp_port} · 等待数据" if s.game_running
               else f"UDP :{self.settings.udp_port} · {t('Game Idle')}")
        pulse = 160 + int(95 * math.sin(monotonic() * 5)) if s.recording else 0
        rec = (f'<span style="color:rgb({pulse},55,55)">●</span> {s.record_rows}  '
               f'{_duration(s.record_duration_s)}' if s.recording else "○ REC")
        car = f'#{s.car_ordinal}   G{s.gear}   {s.speed_kmh:.0f} km/h'
        states = (
            (f"DualSense · {hid}" if s.hid_connected else t("DualSense: Waiting"),
             GREEN if s.hid_connected else MUTED, s.hid_serial),
            (audio, BLUE if s.vcm_running else AMBER if s.hid_rumble_fallback else MUTED, s.vcm_device),
            (udp, GREEN if s.receiving_udp or s.replay_active else MUTED, s.last_error),
            (rec, RED if s.recording else MUTED, s.record_path),
            (car + ("  ↑ SHIFT" if s.shift_cue_active else ""), PURPLE if s.shift_cue_active else BLUE, car),
            (f'{t("Armed" if s.armed else "Standby")} ({self.settings.hotkey_toggle})',
             GREEN if s.armed else AMBER, t("Toggle Feedback")),
        )
        for widget, (text, color, tip) in zip([*self.badges, self.arm], states):
            if widget.text() != text:
                widget.setText(text)
            if widget.toolTip() != tip:
                widget.setToolTip(tip)
            if widget.property("tone") != color:
                widget.setProperty("tone", color)
                border = color if widget is self.arm else "#262D3A"
                widget.setStyleSheet(f"background:#161B22;color:{color};border:1px solid {border};"
                                     "border-radius:13px;padding:7px 9px;font-weight:600")
        self._fit_strip()
        self.play.setText(t("Pause" if s.replay_active and not s.replay_paused and s.replay_progress < 1 else "Play"))
        self.stop.setEnabled(s.replay_active)
        self.progress.setEnabled(s.replay_active)
        if not self.progress.isSliderDown():
            with QSignalBlocker(self.progress):
                self.progress.setValue(round(s.replay_progress * 1000))
        if s.replay_active:
            self._replay_file = s.replay_path
            with QSignalBlocker(self.speed):
                self.speed.setCurrentIndex(self.speed.findData(s.replay_speed))

    def open_dashboard(self):
        self.tabs.setCurrentIndex(0)
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.show()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.setInterval(500 if self.isMinimized() else 33)
        self._poll()

    def hideEvent(self, event):
        if not self._force_quit:
            self.timer.setInterval(500)
        super().hideEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, "timer"):
            self.timer.setInterval(500 if self.isMinimized() or not self.isVisible() else 33)

    def closeEvent(self, event):
        if self._force_quit:
            event.accept()
            return
        event.ignore()
        self.hide()
        if self.tray and self.tray.available and not self._notified:
            self.tray.notify_hidden()
            self._notified = True

    def shutdown(self):
        if self._force_quit:
            return
        self._force_quit = True
        self.hotkey.unregister()
        self.hud.shutdown()
        self.timer.stop()
        if self.tray:
            self.tray.hide()
        if self.save_timer.isActive():
            self.save_timer.stop()
            preferences.save(self.settings)
        self.engine.stop()

    def quit_app(self):
        self.shutdown()
        QApplication.quit()
