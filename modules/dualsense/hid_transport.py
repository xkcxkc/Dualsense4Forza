"""DualSense USB 与蓝牙传输。所有持久设备的读写均在同一线程完成。"""

import logging
import sys
import threading
import time
import zlib

if sys.platform.startswith("linux"):
    from . import _hidraw as hid
else:
    import hid

from . import adaptive_trigger as trigger

_LOG = logging.getLogger(__name__)
_BT_CRC_SEED = zlib.crc32(b"\xA2")
_USB = dict(size=64, offset=1)
_BT = dict(size=78, offset=2)
TRIG_FLAGS = 0x04 | 0x08
# valid_flag0 (buf[base]) bit 0 = EnableRumbleEmulation, bit 1 = UseRumbleNotHaptics
# (disables audio haptics per SDL_hidapi_ps5.c and awalol/DS5Dongle src/utils.h).
# Clearing both bits 0x01 and 0x02 restores USB/BT VCM audio haptics.
_NEUTRAL = (trigger.off(), trigger.off())


def is_bluetooth(info):
    bus = info.get("bus_type")
    if bus in (1, 2):
        return bus == 2
    path = str(info.get("path", "")).lower()
    return any(token in path for token in ("bth", "bluetooth", "00001124", "0005:"))


_is_bluetooth = is_bluetooth


def _serial(value):
    return (value or "").strip().lower().replace(":", "").replace("-", "")


def _backfill(info):
    dev = hid.device()
    try:
        dev.open_path(info["path"])
        data = dev.get_feature_report(0x09, 20)
        if len(data) >= 7 and data[0] == 9 and any(data[1:7]):
            info["serial_number"] = bytes(data[1:7][::-1]).hex(":")
    except (OSError, RuntimeError, AttributeError):
        _LOG.debug("无法读取手柄 MAC", exc_info=True)
    finally:
        dev.close()


def enumerate_dualsenses():
    devices = {}
    for pid in (0x0CE6, 0x0DF2):
        for info in hid.enumerate(0x054C, pid):
            if info.get("usage_page") not in (None, 0, 1) or info.get("usage") not in (None, 0, 5):
                continue
            if not _serial(info.get("serial_number")):
                _backfill(info)
            key = _serial(info.get("serial_number")) or info["path"]
            if key not in devices or is_bluetooth(devices[key]) and not is_bluetooth(info):
                devices[key] = info
    return list(devices.values())


def _report(lay, flags, triggers=_NEUTRAL, motors=(0, 0), speaker_volume=None):
    buf = bytearray(lay["size"])
    base = lay["offset"]
    buf[:base] = b"\x31\x02" if base == 2 else b"\x02"
    buf[base] = flags
    buf[base + 2], buf[base + 3] = motors[1], motors[0]
    if base == 1 and speaker_volume is not None and (flags & 0x20):
        buf[base + 5] = max(0, min(0x64, int(speaker_volume)))
        buf[base + 7] = 0x30  # 内部扬声器通路
    if flags & TRIG_FLAGS:
        for offset, (mode, params) in zip((base + 21, base + 10), triggers):
            buf[offset] = mode
            payload = bytes(params[:10])
            buf[offset + 1:offset + 1 + len(payload)] = payload
    if base == 2:
        buf[74:] = zlib.crc32(buf[:74], _BT_CRC_SEED).to_bytes(4, "little")
    return bytes(buf)


def _led_report(lay, mask: int) -> bytes:
    """Isolated Player LED update (valid_flag0=0 leaves haptics/triggers untouched)."""
    buf = bytearray(lay["size"])
    base = lay["offset"]
    buf[:base] = b"\x31\x02" if base == 2 else b"\x02"
    buf[base] = 0x00
    buf[base + 1] = 0x10  # DS_OUTPUT_VALID_FLAG1_PLAYER_INDICATOR_CONTROL_ENABLE
    buf[base + 43] = (int(mask) & 0x1F) | 0x20  # 5 bottom white LEDs + instant brightness
    if base == 2:
        buf[74:] = zlib.crc32(buf[:74], _BT_CRC_SEED).to_bytes(4, "little")
    return bytes(buf)


def _write(dev, report):
    if dev.write(report) == -1:
        raise OSError("手柄写入失败")


def _pulse(dev, lay, force, duration_s):
    effect = trigger.rigid(force)
    _write(dev, _report(lay, TRIG_FLAGS, (effect, effect)))
    try:
        time.sleep(max(0., duration_s))
    finally:
        _write(dev, _report(lay, TRIG_FLAGS))


def identify_pulse(info, force=120, duration_s=0.15):
    dev = hid.device()
    try:
        dev.open_path(info["path"])
        _pulse(dev, _BT if is_bluetooth(info) else _USB, force, duration_s)
        return True
    except (OSError, RuntimeError):
        return False
    finally:
        dev.close()


class DualSenseHID:
    def __init__(self, enable_startup_pulse=False, startup_pulse_force=120,
                 reconnect_interval_s=2.0, enable_reconnect=True, controller_lock_serial=""):
        self._startup = enable_startup_pulse
        self._force = startup_pulse_force
        self._interval = max(.05, reconnect_interval_s)
        self._reconnect = enable_reconnect
        self._selection = _serial(controller_lock_serial)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._ready = threading.Event()
        self._thread = None
        self._closing = False
        self._rescan = False
        self._serial_number = ""
        self.dev = None
        self.lay = _USB
        self._triggers = _NEUTRAL
        self._motors = (0, 0)
        self._audio = False
        self._speaker = True
        self._speaker_vol = 0x55
        self._player_leds = 0x04
        self._dirty_triggers = self._dirty_mode = self._dirty_leds = False

    @property
    def connected(self) -> bool:
        return self.dev is not None

    @property
    def transport(self) -> str:
        return ("BT" if self.lay is _BT else "USB") if self.connected else ""

    @property
    def dev_serial(self) -> str:
        return self._serial_number

    @property
    def audio_haptics_enabled(self) -> bool:
        return self._audio and self.transport == "USB"

    @property
    def last_triggers(self) -> tuple:
        return self._triggers

    def open(self):
        if self._thread is None or not self._thread.is_alive():
            self._closing = False
            self._ready.clear()
            self._thread = threading.Thread(target=self._io, name="DualSenseHID", daemon=True)
            self._thread.start()
            self._ready.wait(2.)
        return self.connected

    def close(self):
        self._closing = True
        self._wake.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        self.reset_neutral()

    def set_triggers(self, left, right):
        with self._lock:
            if self._triggers == (left, right):
                return
            self._triggers = left, right
            self._dirty_triggers = True
        self._wake.set()

    def set_audio_haptics_mode(self, enabled: bool, force: bool = False,
                               speaker_enabled: bool = True, speaker_volume: int = 0x55):
        vol = max(0, min(0x64, int(speaker_volume)))
        spk = bool(speaker_enabled)
        with self._lock:
            if self.transport == "BT":
                return
            if (not force and self._audio == enabled and self._motors == (0, 0)
                    and self._speaker == spk and self._speaker_vol == vol):
                return
            self._audio = enabled
            self._speaker = spk
            self._speaker_vol = vol
            self._motors = (0, 0)
            self._dirty_mode = True
        self._wake.set()

    def set_hid_rumble(self, macro: float, micro: float):
        motors = tuple(int(255 * min(1., max(0., value))) for value in (macro, micro))
        with self._lock:
            if not self._audio and self._motors == motors and self._dirty_mode:
                return
            self._audio = False
            self._motors = motors
            self._dirty_mode = True
        self._wake.set()

    def set_player_leds(self, mask: int) -> None:
        val = int(mask) & 0x1F
        with self._lock:
            if self._player_leds == val:
                return
            self._player_leds = val
            self._dirty_leds = True
        self._wake.set()

    def reset_neutral(self):
        with self._lock:
            self._triggers = _NEUTRAL
            self._motors = (0, 0)
            self._audio = False
            self._player_leds = 0x04
            self._dirty_triggers = self._dirty_mode = self._dirty_leds = True
        self._wake.set()

    def set_reconnect_enabled(self, enabled: bool):
        self._reconnect = enabled
        self._wake.set()

    def set_reconnect_interval(self, interval_s: float):
        self._interval = max(.05, interval_s)
        self._wake.set()

    def set_selection(self, lock_serial: str):
        selection = _serial(lock_serial)
        if self._selection != selection:
            self._selection = selection
            self.force_reconnect()

    def force_reconnect(self):
        with self._lock:
            self._rescan = True
        self._wake.set()

    def _connect(self):
        for info in enumerate_dualsenses():
            serial = info.get("serial_number") or ""
            if self._selection and _serial(serial) != self._selection:
                continue
            dev = hid.device()
            lay = _BT if is_bluetooth(info) else _USB
            try:
                dev.open_path(info["path"])
                dev.set_nonblocking(1)
                if self._startup:
                    _pulse(dev, lay, self._force, .15)
            except (OSError, RuntimeError):
                dev.close()
                continue
            with self._lock:
                self.lay = lay
                self._serial_number = serial
                self._last_input_at = time.monotonic()
                if lay is _BT:
                    self._audio = False
                self._dirty_mode |= self._audio or any(self._motors)
                self._dirty_triggers |= self._triggers != _NEUTRAL
                self.dev = dev
            break

    def _disconnect(self):
        dev, self.dev = self.dev, None
        self._serial_number = ""
        if dev is not None:
            try:
                _write(dev, _report(self.lay, TRIG_FLAGS))
                _write(dev, _led_report(self.lay, 0x04))
            except (OSError, RuntimeError):
                pass
            finally:
                dev.close()

    def _exchange(self):
        with self._lock:
            mode, triggers, leds = self._dirty_mode, self._dirty_triggers, self._dirty_leds
            self._dirty_mode = self._dirty_triggers = self._dirty_leds = False
            audio, motors, effects = self._audio, self._motors, self._triggers
            speaker, speaker_vol = self._speaker, self._speaker_vol
            player_leds = self._player_leds
        if mode:
            if audio:
                flags = (0x20 | 0x80) if (speaker and self.lay is _USB) else 0x00
                _write(self.dev, _report(self.lay, flags, motors=(0, 0),
                                         speaker_volume=speaker_vol if speaker else None))
            else:
                flags = 0x03 if any(motors) else 0x00
                _write(self.dev, _report(self.lay, flags, motors=motors))
        if triggers:
            _write(self.dev, _report(self.lay, TRIG_FLAGS, effects))
        if leds:
            _write(self.dev, _led_report(self.lay, player_leds))

        # 一次唤醒排空积压，避免拔出后仍从队列读到旧输入。
        got_any = False
        for _ in range(128):
            data = self.dev.read(self.lay["size"], timeout_ms=0)
            if not data:
                break
            got_any = True
        if got_any:
            self._last_input_at = time.monotonic()
        elif time.monotonic() - self._last_input_at >= 2.45:
            raise OSError("手柄输入超时")

    def _io(self):
        last_attempt = None
        try:
            while not self._closing:
                self._wake.clear()
                with self._lock:
                    rescan, self._rescan = self._rescan, False
                try:
                    if rescan:
                        self._disconnect()
                        last_attempt = None
                    if not self.connected and (last_attempt is None or
                            self._reconnect and time.monotonic() - last_attempt >= self._interval):
                        last_attempt = time.monotonic()
                        self._connect()
                    if self.connected:
                        self._exchange()
                except (OSError, RuntimeError):
                    _LOG.debug("手柄通信中断", exc_info=True)
                    self._disconnect()
                    last_attempt = time.monotonic()
                self._ready.set()
                self._wake.wait(0.05)
        finally:
            self._ready.set()
            self._disconnect()
