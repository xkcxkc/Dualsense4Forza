"""四声道 VCM 合成与可选的 WASAPI 输出。"""

import queue
import threading
from collections import deque

import numpy as np

SAMPLE_RATE = 48000
CHANNELS = 4
BLOCK_SIZE = 480


class VCMAudioSynth:
    """仅由渲染线程操作。频率、增益和噪声滤波状态跨块保留。"""

    def __init__(self, sample_rate: int = SAMPLE_RATE):
        self.sample_rate = sample_rate
        self._ramp = max(1, round(sample_rate * .008))
        self._phase = np.zeros(5)
        self._gain = np.zeros(7)
        self._voices = []
        self._speaker_voices = []
        self._rng = np.random.default_rng(12345)
        self._lp_hi = np.zeros(2)
        self._lp_lo = np.zeros(2)
        self._reset_left = 0
        self._duck_left = 0
        self._duck_recover = max(1, round(0.020 * self.sample_rate))
        self._pending = []
        self._pending_speaker = []
        self._prepare(BLOCK_SIZE)

    def _prepare(self, frames):
        self._samples = np.arange(frames, dtype=float)
        self._fade = np.minimum((self._samples + 1) / self._ramp, 1.)
        # 宽带触感纹理（115–290 Hz）：两个一阶低通相减形成开放颗粒带通，分段累加避免浮点溢出。
        self._pole_hi = float(np.exp(-2.0 * np.pi * 290.0 / self.sample_rate))
        self._pole_lo = float(np.exp(-2.0 * np.pi * 115.0 / self.sample_rate))
        self._tex_chunk = max(16, min(256, int(3.0 / max(1e-6, -np.log(self._pole_hi)))))
        idx = np.arange(1, self._tex_chunk + 1, dtype=float)[:, None]
        self._pow_hi = self._pole_hi ** idx
        self._pow_lo = self._pole_lo ** idx
        p_hi, p_lo = self._pole_hi, self._pole_lo
        bp_var = (
            (1.0 - p_hi) / (1.0 + p_hi)
            + (1.0 - p_lo) / (1.0 + p_lo)
            - 2.0 * (1.0 - p_hi) * (1.0 - p_lo) / (1.0 - p_hi * p_lo)
        )
        self._bp_norm = 1.0 / np.sqrt(max(bp_var, 1e-12))

    def _one_pole_lp(self, src, pole, powers, state):
        out = np.empty_like(src)
        gain = 1.0 - pole
        for start in range(0, len(src), self._tex_chunk):
            n = min(self._tex_chunk, len(src) - start)
            pw = powers[:n]
            part = out[start:start + n]
            np.multiply(src[start:start + n], gain / pw, out=part)
            np.cumsum(part, axis=0, out=part)
            part += state
            part *= pw
            state[:] = part[-1]
        return out

    def _texture(self, frames):
        noise = self._rng.standard_normal((frames, 2))
        hi = self._one_pole_lp(noise, self._pole_hi, self._pow_hi, self._lp_hi)
        lo = self._one_pole_lp(noise, self._pole_lo, self._pow_lo, self._lp_lo)
        return np.tanh((hi - lo) * (self._bp_norm * 0.65))

    def reset(self):
        """下一次渲染先淡出旧信号，再清空相位。"""
        if not np.any(self._gain[:5]) and not self._voices and not self._speaker_voices:
            self._phase.fill(0)
            self._gain.fill(0)
            self._lp_hi.fill(0)
            self._lp_lo.fill(0)
            self._reset_left = 0
        elif not self._reset_left:
            self._reset_left = self._ramp
        self._pending.clear()
        self._pending_speaker.clear()
        self._duck_left = 0

    def _tone(self, freq_hz: float, duration_s: float, harmonic: float = 0.0) -> np.ndarray:
        n = max(1, round(duration_s * self.sample_rate))
        t = np.arange(n) / self.sample_rate
        w = 2 * np.pi * t
        wave = np.sin(w * freq_hz)
        if harmonic:
            wave = wave + harmonic * np.sin(w * freq_hz * 2.0)
        wave *= np.sin(0.5 * np.pi * np.minimum(t / 0.003, 1.0)) ** 2
        wave *= np.minimum((t[-1] - t) / 0.004, 1.0)
        return wave

    def push_impulses(self, impulses):
        for event in impulses:
            kind = event.kind
            if kind == "shift_cue":
                # 压低背景震动后打出非对称双敲："咚(62Hz,45ms) — 静(55ms) — 嗒(112Hz,55ms)"
                p1 = self._tone(62.0, 0.045, harmonic=0.25)
                gap = np.zeros(round(0.055 * self.sample_rate))
                p2 = self._tone(112.0, 0.055, harmonic=0.30)
                wave = np.concatenate((p1, gap, p2))
                if not self._reset_left:
                    self._duck_left = max(self._duck_left, round(0.175 * self.sample_rate))
                voices = self._pending if self._reset_left else self._voices
                voices.append(wave[:, None] * np.array([event.left, event.right]))
            elif kind == "speaker_beep":
                # 手柄内置扬声器 Ch0/Ch1 上扬双音提示（26ms G6 -> 18ms 间隔 -> 42ms C7）
                b1 = self._tone(1568.0, 0.026, harmonic=0.15)
                gap = np.zeros(round(0.018 * self.sample_rate))
                b2 = self._tone(2093.0, 0.042, harmonic=0.15)
                wave = np.concatenate((b1, gap, b2))
                voices = self._pending_speaker if self._reset_left else self._speaker_voices
                voices.append(wave[:, None] * np.array([event.left, event.right]))
            elif kind in ("impact", "shift_thump"):
                if kind == "shift_thump":
                    duration = max(0.055, min(0.12, event.duration_ms / 1000.0))
                else:
                    duration = max(0.005, min(5.0, event.duration_ms / 1000.0))
                t = np.arange(round(duration * self.sample_rate)) / self.sample_rate
                w = 2 * np.pi * t
                if kind == "impact":
                    f0 = np.clip(event.freq_hz, 42.0, 72.0)
                    wave = np.sin(w * f0) + 0.32 * np.sin(w * f0 * 2.0) + 0.14 * np.sin(w * f0 * 3.1)
                    wave *= np.exp(-2.6 * t / duration)
                else:
                    wave = np.sin(w * 58.0) + 0.45 * np.sin(w * 116.0) + 0.22 * np.sin(w * 185.0)
                    wave *= np.exp(-2.4 * t / duration)
                wave *= np.sin(.5 * np.pi * np.minimum(t / .002, 1)) ** 2
                wave *= np.minimum((t[-1] - t) / .003, 1)
                voices = self._pending if self._reset_left else self._voices
                voices.append(wave[:, None] * np.array([event.left, event.right]))
            else:
                continue

    def render_block(self, frames: int, state) -> np.ndarray:
        out = np.zeros((frames, CHANNELS), dtype=np.float32)
        if not frames:
            return out
        if frames > len(self._samples):
            self._prepare(frames)
        x = self._samples[:frames, None]
        fade = self._fade[:frames, None]
        if state is None or self._reset_left:
            target = np.zeros(7)
            freq = getattr(self, "_freq", np.array([55., 55., 215., 215., 80.]))
        else:
            target = np.array([state.macro_left, state.macro_right, state.micro_left,
                               state.micro_right, state.engine_level, state.micro_grit_left,
                               state.micro_grit_right], dtype=float)
            freq = np.array([state.macro_freq_left, state.macro_freq_right,
                             state.micro_freq_left, state.micro_freq_right, state.engine_freq])
            freq = np.clip(np.nan_to_num(freq), [38, 38, 135, 135, 45], [82, 82, 300, 300, 130])
            self._freq = freq
            np.nan_to_num(target, copy=False, posinf=0, neginf=0)
            target[5:] = np.clip(target[5:], 0, 1)
        gain = self._gain + fade * (target - self._gain)
        self._gain[:] = gain[-1]
        step = freq * (2 * np.pi / self.sample_rate)
        phase = self._phase + x * step
        self._phase[:] = (self._phase + frames * step) % (2 * np.pi)
        wave = np.sin(phase)
        sig = (
            wave[:, :2]
            + 0.26 * np.sin(2.0 * phase[:, :2])
            + 0.13 * np.sin(3.0 * phase[:, :2])
        ) * gain[:, :2]
        micro_carrier = wave[:, 2:4] + 0.16 * np.sin(2.0 * phase[:, 2:4])
        tex = self._texture(frames)
        sig += gain[:, 2:4] * (micro_carrier * (1.0 + 0.25 * gain[:, 5:] * tex) + 0.36 * gain[:, 5:] * tex)
        eng_wave = (
            0.72 * wave[:, 4:]
            + 0.38 * np.sin(2.0 * phase[:, 4:])
            + 0.18 * np.sin(3.0 * phase[:, 4:])
        )
        sig += eng_wave * gain[:, 4:5]
        if self._duck_left > 0:
            rem = self._duck_left - x[:, 0]
            duck = np.where(
                rem <= 0,
                1.0,
                np.where(rem > self._duck_recover, 0.08, 1.0 - 0.92 * (rem / self._duck_recover)),
            )
            sig *= duck[:, None]
            self._duck_left = max(0, self._duck_left - frames)
        remaining = []
        for voice in self._voices:
            sig[:len(voice)] += voice[:frames]
            if len(voice) > frames:
                remaining.append(voice[frames:])
        self._voices = remaining
        spk = np.zeros((frames, 2), dtype=float)
        spk_remaining = []
        for voice in self._speaker_voices:
            spk[:len(voice)] += voice[:frames]
            if len(voice) > frames:
                spk_remaining.append(voice[frames:])
        self._speaker_voices = spk_remaining
        if self._reset_left:
            fade_out = np.maximum(self._reset_left - x - 1, 0) / self._ramp
            sig *= fade_out
            spk *= fade_out
            self._reset_left = max(0, self._reset_left - frames)
            if not self._reset_left:
                self._voices, self._pending = self._pending, []
                self._speaker_voices, self._pending_speaker = self._pending_speaker, []
                self._phase.fill(0)
                self._gain.fill(0)
                self._lp_hi.fill(0)
                self._lp_lo.fill(0)
        # 0.80 以下保持线性通透，0.80 以上平滑软限幅严格约束在 [-1, 1]
        abs_sig = np.abs(sig)
        over = abs_sig > 0.80
        if np.any(over):
            sig[over] = np.sign(sig[over]) * (0.80 + 0.20 * np.tanh((abs_sig[over] - 0.80) / 0.20))
        np.clip(spk, -0.95, 0.95, out=spk)
        out[:, :2] = np.nan_to_num(spk, copy=False)
        out[:, 2:] = np.nan_to_num(sig, copy=False)
        return out


_PA_LOCK = threading.Lock()


def refresh_audio_devices() -> bool:
    """Re-initialize PortAudio so hot-plugged USB audio devices become visible.

    Only call when no PortAudio stream is open.
    """
    try:
        import sounddevice as sd
        with _PA_LOCK:
            if hasattr(sd, "_terminate") and hasattr(sd, "_initialize"):
                sd._terminate()
                sd._initialize()
                return True
        return False
    except Exception:
        return False


def list_audio_devices(refresh: bool = False) -> list[dict]:
    if refresh:
        refresh_audio_devices()
    try:
        import sounddevice as sd
        with _PA_LOCK:
            hosts = sd.query_hostapis()
            devices = sd.query_devices()
    except (ImportError, OSError):
        return []
    except (RuntimeError, getattr(sd, "PortAudioError", OSError)):
        return []
    result = []
    for i, device in enumerate(devices):
        channels = device["max_output_channels"]
        if channels < CHANNELS or "wasapi" not in hosts[device["hostapi"]]["name"].lower():
            continue
        name = device["name"]
        result.append(dict(index=i, name=name, channels=channels,
                           samplerate=device["default_samplerate"],
                           is_dualsense=any(s in name.lower() for s in ("dualsense", "wireless controller"))))
    return result


def find_dualsense_audio_device(preferred_name: str = "", refresh: bool = False) -> tuple[int | None, str]:
    devices = list_audio_devices(refresh=refresh)
    key = preferred_name.strip().casefold()
    if key:
        for device in devices:
            if key in device["name"].casefold():
                return device["index"], device["name"]
    for device in devices:
        if device["is_dualsense"]:
            return device["index"], device["name"]
    return None, ""


class VCMAudioOutput:
    def __init__(self, device_name: str = "", sample_rate: int = SAMPLE_RATE):
        self._name = device_name
        self._rate = sample_rate
        self._stream = None
        self._running = False
        self._mode = "stopped"
        self._label = ""
        self._lock = threading.Lock()
        self._ctl_lock = threading.Lock()
        self._ctl_thread: threading.Thread | None = None
        self._cmd_q: queue.Queue | None = None
        self._state = None
        self._events = deque()
        self._silence = False

    @property
    def running(self) -> bool:
        return self._running

    @property
    def mode(self) -> str:
        return self._mode if self._running else "stopped"

    @property
    def device_label(self) -> str:
        return self._label

    def update_state(self, state):
        with self._lock:
            self._state = state
            self._events.extend(state.impulses)

    def push_impulses(self, impulses):
        with self._lock:
            self._events.extend(impulses)

    def silence(self):
        with self._lock:
            self._state = None
            self._events.clear()
            self._silence = True

    def _callback(self, outdata, frames, time_info, status):
        with self._lock:
            state, events, silence = self._state, self._events, self._silence
            self._events = deque()
            self._silence = False
        if silence:
            self._synth.reset()
        if events:
            self._synth.push_impulses(events)
        buf = self._synth.render_block(frames, state)
        if self._mode == "exclusive":
            outdata[:] = (buf * 32000.0).astype(np.int16)
        else:
            outdata[:] = buf

    def _control_loop(self, cmd_q: queue.Queue) -> None:
        """Own PortAudio/WASAPI stream create/start/stop/close on one thread for COM safety."""
        while True:
            cmd, done, result = cmd_q.get()
            if cmd == "start":
                ok = self._start_impl()
                if result is not None:
                    result.append(ok)
                done.set()
                if not ok:
                    return
            elif cmd == "stop":
                try:
                    self._stop_impl()
                finally:
                    done.set()
                return

    def _try_open(self, index: int, label: str) -> bool:
        import sounddevice as sd
        for mode, dtype in (("exclusive", "int16"), ("shared", "float32")):
            stream = None
            try:
                with _PA_LOCK:
                    rate = int(sd.query_devices(index)["default_samplerate"] or self._rate)
                    settings = dict(device=index, samplerate=rate, channels=CHANNELS, dtype=dtype,
                                    extra_settings=sd.WasapiSettings(exclusive=mode == "exclusive"))
                    sd.check_output_settings(**settings)
                    self._synth = VCMAudioSynth(rate)
                    self._mode = mode
                    stream = sd.OutputStream(**settings, blocksize=round(rate * .01), callback=self._callback)
                    stream.start()
            except (RuntimeError, OSError, ValueError, TypeError, getattr(sd, "PortAudioError", OSError)):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                self._mode = "stopped"
                continue
            self._stream = stream
            self._label = label
            self._running = True
            return True
        return False

    def _start_impl(self) -> bool:
        if self._running:
            return True
        if self._stream is not None:
            self._stop_impl()
        index, label = find_dualsense_audio_device(self._name)
        refreshed = False
        if index is None:
            refreshed = True
            index, label = find_dualsense_audio_device(self._name, refresh=True)
        if index is not None and self._try_open(index, label):
            return True
        if not refreshed:
            index, label = find_dualsense_audio_device(self._name, refresh=True)
            if index is not None and self._try_open(index, label):
                return True
        return False

    def _stop_impl(self) -> None:
        self._running = False
        stream, self._stream = self._stream, None
        self.silence()
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()
        self._mode = "stopped"
        self._label = ""

    def start(self) -> bool:
        with self._ctl_lock:
            if self._running:
                return True
            if self._ctl_thread is None or not self._ctl_thread.is_alive():
                self._cmd_q = queue.Queue()
                self._ctl_thread = threading.Thread(
                    target=self._control_loop,
                    args=(self._cmd_q,),
                    name="VCMControl",
                    daemon=True,
                )
                self._ctl_thread.start()
            cmd_q = self._cmd_q
            done = threading.Event()
            result: list[bool] = []
            cmd_q.put(("start", done, result))
        done.wait(10.0)
        ok = bool(result and result[0])
        if not ok:
            with self._ctl_lock:
                th = self._ctl_thread
                if th is not None and th is not threading.current_thread():
                    th.join(timeout=2.0)
                if th is not None and not th.is_alive():
                    self._ctl_thread = None
                    self._cmd_q = None
        return ok

    def stop(self) -> None:
        self.silence()
        with self._ctl_lock:
            th = self._ctl_thread
            cmd_q = self._cmd_q
            if th is None or not th.is_alive() or cmd_q is None:
                self._stop_impl()
                self._ctl_thread = None
                self._cmd_q = None
                return
            if th is threading.current_thread():
                self._stop_impl()
                return
            done = threading.Event()
            cmd_q.put(("stop", done, None))
        done.wait(5.0)
        th.join(timeout=5.0)
        with self._ctl_lock:
            if self._ctl_thread is th and not th.is_alive():
                self._ctl_thread = None
                self._cmd_q = None

    def set_device_name(self, name: str):
        if self._name != name:
            self._name = name
            if self.running:
                self.stop()
                self.start()
