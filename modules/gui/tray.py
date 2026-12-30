"""系统托盘及状态图标。"""
from PySide6.QtCore import QObject, Qt, QRectF
from PySide6.QtGui import QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from lang import t
from modules.config.settings import PRESET_META


def build_tray_icon(armed: bool, recording: bool, connected: bool) -> QIcon:
    size = QPixmap(64, 64)
    size.fill(Qt.transparent)
    color = QColor("#8B949E" if not connected else "#3FB950" if armed else "#D29922")
    with QPainter(size) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#F85149" if recording else "#262D3A"), 5))
        p.setBrush(QColor("#0E1117"))
        p.drawEllipse(QRectF(3, 3, 58, 58))
        p.setPen(QPen(color, 7, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(12, 12, 40, 40), -40 * 16, 260 * 16)
        p.drawLine(32, 32, 44, 20)
        p.setBrush(color)
        p.drawEllipse(28, 28, 8, 8)
    return QIcon(size)


class TrayController(QObject):
    def __init__(self, settings, engine, window):
        super().__init__(window)
        self.settings = settings
        self.window = window
        window.tray = self
        self.icon = QSystemTrayIcon(self)
        self.menu = QMenu(window)
        self.menu.addAction(t("Open Dashboard"), window.open_dashboard)
        self.toggle = self.menu.addAction(t("Toggle Feedback"), window.toggle_feedback)
        menu = self.menu.addMenu(t("Presets"))
        group = QActionGroup(menu)
        self.actions = {}
        for key, meta in PRESET_META.items():
            action = menu.addAction(t(meta["label_key"]))
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda checked=False, k=key: window.select_preset(k))
            self.actions[key] = action
        self.menu.addAction(t("Open Recordings Folder"), window.open_recordings)
        self.menu.addSeparator()
        self.menu.addAction(t("Quit"), window.quit_app)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self._state = None
        self.update(engine.get_snapshot())
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        if self.available:
            self.icon.show()

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.window.open_dashboard()

    def update(self, snap):
        state = snap.armed, snap.recording, snap.hid_connected
        if state != self._state:
            self._state = state
            icon = build_tray_icon(*state)
            self.icon.setIcon(icon)
            self.window.setWindowIcon(icon)
        label = f'{t("Toggle Feedback")} ({self.settings.hotkey_toggle})'
        if label != self.toggle.text():
            self.toggle.setText(label)
        for key, action in self.actions.items():
            if action.isChecked() != (key == self.settings.preset_name):
                action.setChecked(key == self.settings.preset_name)
        parts = [t("Armed" if snap.armed else "Standby"),
                 snap.hid_transport if snap.hid_connected else t("DualSense: Waiting")]
        if snap.recording:
            parts.append(t("Recording"))
        tip = "DualSense  •  " + "  ·  ".join(parts)
        if tip != self.icon.toolTip():
            self.icon.setToolTip(tip)

    def notify_hidden(self):
        if self.available:
            self.icon.showMessage(t("Forza Motorsport DualSense v2"),
                                  t("Running in background tray. Press {hotkey} to toggle feedback.")
                                  .format(hotkey=self.settings.hotkey_toggle),
                                  QSystemTrayIcon.NoIcon, 2500)

    def hide(self):
        self.icon.hide()
