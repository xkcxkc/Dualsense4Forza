"""离线验证扳机报文和 VCM 合成，无需连接手柄。"""

from time import perf_counter
from types import SimpleNamespace

import numpy as np
import pytest

from modules.dualsense import adaptive_trigger as trigger
from modules.dualsense.vcm_audio import BLOCK_SIZE, SAMPLE_RATE, VCMAudioSynth


def state(**changes):
    values = dict(macro_left=0., macro_right=0., macro_freq_left=55., macro_freq_right=68.,
                  micro_left=0., micro_right=0., micro_freq_left=210., micro_freq_right=245.,
                  micro_grit_left=.9, micro_grit_right=.8, engine_level=0., engine_freq=90.,
                  impulses=())
    values.update(changes)
    return SimpleNamespace(**values)


def impulse(kind, left=1., right=1.):
    return SimpleNamespace(kind=kind, left=left, right=right, freq_hz=50., duration_ms=120)


def test_uniform_vibration():
    mode, params = trigger.vibrate_zones(2, 90, wall_zones=0)
    assert mode == trigger.M_VIBRATE_ZONES
    assert trigger.unpack_zone_strengths(params) == [2] * 10
    assert params[6:] == (0, 0, 90, 0)


def test_simple_vibration():
    assert trigger.vibrate_simple(17, 43, 81) == (trigger.M_VIBRATE, (81, 43, 17))


def test_front_channels_silent():
    synth = VCMAudioSynth()
    synth.push_impulses([impulse(k) for k in ("impact", "shift_thump", "shift_cue")])
    buf = synth.render_block(7200, state(macro_left=.3, macro_right=.3, micro_left=.4,
                                         micro_right=.4, engine_level=.2))
    assert buf.shape == (7200, 4) and buf.dtype == np.float32
    assert not np.any(buf[:, :2])
    assert np.all(np.max(abs(buf[:, 2:]), axis=0) > .1)


@pytest.mark.parametrize("side", [0, 1])
def test_isolation(side):
    synth = VCMAudioSynth()
    synth.push_impulses([impulse("impact", 1-side, side)])
    buf = synth.render_block(4800, state(macro_left=1-side, macro_right=side,
                                         micro_left=1-side, micro_right=side))
    assert np.linalg.norm(buf[:, 2+side]) > 1000 * np.linalg.norm(buf[:, 3-side])
    assert not np.any(buf[:, 3-side])


@pytest.mark.parametrize("layer,lo,hi", [("macro", 38, 82), ("micro", 135, 300)])
def test_spectrum(layer, lo, hi):
    synth = VCMAudioSynth()
    s = state(**{layer + "_left": .6})
    wave = np.concatenate([synth.render_block(BLOCK_SIZE, s)[:, 2] for _ in range(100)])
    peak = np.fft.rfftfreq(len(wave), 1/SAMPLE_RATE)[np.argmax(abs(np.fft.rfft(wave)))]
    assert lo <= peak <= hi


def test_shift_cue():
    synth = VCMAudioSynth()
    synth.push_impulses([impulse("shift_cue")])
    buf = np.concatenate([synth.render_block(480, state()) for _ in range(17)])
    assert not np.any(buf[:, :2])
    energy = np.sum(buf[:, 2].reshape(170, 48) ** 2, axis=1)
    assert energy[:45].max() > 5
    assert energy[100:155].max() > 5
    assert not np.any(energy[45:100]) and not np.any(energy[155:])

    # 验证压低背景震动：持续 0.8 强度的 macro 在 55ms 静音空档内应衰减 >85%。
    base = VCMAudioSynth()
    bg_wave = np.concatenate([base.render_block(480, state(macro_left=0.8))[:, 2] for _ in range(17)])
    bg_gap_energy = np.sum(bg_wave.reshape(170, 48)[50:95] ** 2)

    ducked = VCMAudioSynth()
    ducked.render_block(480, state(macro_left=0.8))
    ducked.push_impulses([impulse("shift_cue")])
    d_wave = np.concatenate([ducked.render_block(480, state(macro_left=0.8))[:, 2] for _ in range(17)])
    d_gap_energy = np.sum(d_wave.reshape(170, 48)[50:95] ** 2)
    assert d_gap_energy < bg_gap_energy * 0.15


def test_speaker_beep_front_channels_only():
    synth = VCMAudioSynth()
    synth.push_impulses([impulse("speaker_beep", left=0.4, right=0.4)])
    buf = synth.render_block(4800, state())
    assert np.any(buf[:, :2])
    assert np.allclose(buf[:, 0], buf[:, 1])
    assert not np.any(buf[:, 2:])
    assert np.max(np.abs(buf[:, :2])) <= 0.95
    energy = np.sum(buf[:4320, 0].reshape(90, 48) ** 2, axis=1)
    assert energy[:26].max() > 0.5
    assert energy[44:86].max() > 0.5
    assert not np.any(energy[26:44]) and not np.any(energy[86:])


def test_overdrive():
    synth = VCMAudioSynth()
    synth.push_impulses([impulse(k) for k in ("impact", "shift_cue", "shift_thump")] * 16)
    buf = synth.render_block(9600, state(macro_left=2., macro_right=2., micro_left=2.,
                                         micro_right=2., engine_level=2.))
    assert np.isfinite(buf).all()
    assert np.max(abs(buf)) <= 1.


def test_silence_ramp():
    synth = VCMAudioSynth()
    active = synth.render_block(480, state(macro_left=.8, macro_freq_left=75))
    fading = synth.render_block(480, state())
    assert abs(active[-1, 2]) > .5
    assert abs(active[-1, 2] - fading[0, 2]) < .02
    assert not np.any(fading[384:])


def test_render_budget():
    synth = VCMAudioSynth()
    s = state(macro_left=.4, macro_right=.3, micro_left=.3, micro_right=.4, engine_level=.2)
    synth.render_block(480, s)
    start = perf_counter()
    for _ in range(100):
        synth.render_block(480, s)
    assert (perf_counter() - start) / 100 < .002


def test_soft_knee_linear_headroom():
    synth = VCMAudioSynth()
    # 纯 macro_left=0.58 在 0.80 线性区内不应被全局 tanh 压缩
    s = state(macro_left=.58, macro_freq_left=55.)
    synth.render_block(480, s)
    buf = synth.render_block(4800, s)[:, 2]
    # 预期线性峰值：0.58 * max(sin(p) + 0.26*sin(2p) + 0.13*sin(3p)) ≈ 0.58 * 1.158 = 0.672
    expected_peak = 0.58 * float(np.max(np.abs(
        np.sin(np.linspace(0, 2 * np.pi, 4096))
        + 0.26 * np.sin(2 * np.linspace(0, 2 * np.pi, 4096))
        + 0.13 * np.sin(3 * np.linspace(0, 2 * np.pi, 4096))
    )))
    assert expected_peak < 0.80
    assert np.max(np.abs(buf)) == pytest.approx(expected_peak, abs=0.01)
    assert np.max(np.abs(buf)) > float(np.tanh(expected_peak)) + 0.05


def test_haptics_open_road_and_gain_scaling():
    from modules.config.settings import Settings
    from modules.physics import HapticsMapper
    from modules.telemetry.packet import TelemetryFrame

    # 路肩：1.0x 已显著强于旧版，2.0x 进一步放大
    f_curb = TelemetryFrame(is_race_on=True, speed_ms=45., wheel_on_rumble_strip_fl=1.0, gear=3)
    m1, m2 = HapticsMapper(), HapticsMapper()
    h1 = m1.update(f_curb, Settings(macro_gain=1.0), 0.016)
    h2 = m2.update(f_curb, Settings(macro_gain=2.0), 0.016)
    assert h1.macro_left > 0.55 and h1.macro_right == 0.0
    assert h2.macro_left > h1.macro_left * 1.4

    # 正常铺装路面（连续 susp_delta=0.015）应有清晰连续的 macro 与 micro 路感
    m_road = HapticsMapper()
    s_road = Settings(macro_gain=1.0, micro_gain=1.0)
    f_r = TelemetryFrame(is_race_on=True, speed_ms=45., norm_suspension_travel_fl=0.50,
                         norm_suspension_travel_fr=0.50, gear=4, rpm=6500., max_rpm=8500., accel=255)
    m_road.update(f_r, s_road, 0.016)
    for susp in (0.515, 0.500, 0.515):
        f_r.norm_suspension_travel_fl = susp
        f_r.norm_suspension_travel_fr = susp
        h_road = m_road.update(f_r, s_road, 0.016)
    assert h_road.macro_left > 0.08 and h_road.micro_left > 0.12
    assert h_road.engine_level > 0.12

    # 左转（accel_x = -11.0）应主要加载右外侧轮胎
    m_turn = HapticsMapper()
    f_turn = TelemetryFrame(is_race_on=True, speed_ms=40., accel_x=-11.0,
                            tire_slip_angle_fr=0.9, tire_slip_angle_fl=0.8, gear=3)
    h_turn = m_turn.update(f_turn, Settings(micro_gain=1.0), 0.016)
    assert h_turn.micro_right > h_turn.micro_left * 2.0


def test_curb_material_tier_differentiation():
    from modules.config.settings import Settings
    from modules.physics import HapticsMapper
    from modules.telemetry.packet import TelemetryFrame

    s = Settings(macro_gain=1.0, micro_gain=1.0)

    # 1. 平涂缓冲区/路缘（curb=0, surf=1.8）：纯 micro 持续轻震，macro 保持 0 正交隔离
    h_apron = HapticsMapper().update(
        TelemetryFrame(is_race_on=True, speed_ms=40., surface_rumble_fl=1.8, gear=3), s, 0.016
    )
    assert h_apron.macro_left == 0.0 and h_apron.micro_left > 0.35

    # 2. 四级路肩材质递增：平涂(1.5) < 中等(2.6) < 锯齿(3.8) < 香肠(6.0)
    def eval_tier(surf: float):
        m = HapticsMapper()
        synth = VCMAudioSynth()
        macs, rms_list = [], []
        f = TelemetryFrame(is_race_on=True, speed_ms=40., wheel_on_rumble_strip_fl=1.0,
                           surface_rumble_fl=surf, gear=3)
        for _ in range(30):
            st = m.update(f, s, 1 / 60)
            macs.append(st.macro_left)
            buf = synth.render_block(800, st)[:, 2]
            rms_list.append(float(np.sqrt(np.mean(buf * buf))))
        return macs, float(np.mean(rms_list[5:]))

    m15, r15 = eval_tier(1.5)
    m26, r26 = eval_tier(2.6)
    m38, r38 = eval_tier(3.8)
    m60, r60 = eval_tier(6.0)
    assert max(m15) < max(m26) < max(m38) < max(m60)
    assert r15 < r26 < r38 < r60
    # 平涂路肩应平滑连续，锯齿路肩应有明显棱纹峰谷比
    assert max(m15) / min(m15) < 1.4
    assert max(m38) / min(m38) > 2.5

    # 3. 左右同时压不同材质路肩：各自独立强度和频率
    h_stereo = HapticsMapper().update(
        TelemetryFrame(
            is_race_on=True, speed_ms=40.,
            wheel_on_rumble_strip_fl=1.0, surface_rumble_fl=2.6,
            wheel_on_rumble_strip_fr=1.0, surface_rumble_fr=1.5, gear=3,
        ), s, 0.016
    )
    assert h_stereo.macro_left > h_stereo.macro_right * 1.3
    assert h_stereo.macro_freq_left != h_stereo.macro_freq_right


def test_list_audio_devices_refresh_flag(monkeypatch):
    import sys
    import types
    from modules.dualsense import vcm_audio

    refreshes = []
    monkeypatch.setattr(vcm_audio, "refresh_audio_devices", lambda: refreshes.append(True) or True)
    fake_sd = types.SimpleNamespace(
        PortAudioError=RuntimeError,
        query_hostapis=lambda: [{"name": "Windows WASAPI"}],
        query_devices=lambda: [{
            "name": "DualSense Wireless Controller",
            "hostapi": 0,
            "max_output_channels": 4,
            "default_samplerate": 48000.0,
        }],
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    vcm_audio.list_audio_devices()
    assert len(refreshes) == 0
    devices = vcm_audio.list_audio_devices(refresh=True)
    assert len(refreshes) == 1
    assert len(devices) == 1 and devices[0]["is_dualsense"] is True


def test_vcm_output_refreshes_portaudio_on_hotplug_and_stale_index(monkeypatch):
    from modules.dualsense import vcm_audio

    # Case 1: controller powered on after PortAudio initialized
    calls_1 = []
    opened_1 = []

    def fake_find_1(preferred_name="", refresh=False):
        calls_1.append((preferred_name, refresh))
        return (25, "DualSense") if refresh else (None, "")

    out_1 = vcm_audio.VCMAudioOutput()
    monkeypatch.setattr(vcm_audio, "find_dualsense_audio_device", fake_find_1)
    monkeypatch.setattr(out_1, "_try_open", lambda idx, lbl: opened_1.append((idx, lbl)) or True)
    assert out_1._start_impl() is True
    assert calls_1 == [("", False), ("", True)]
    assert opened_1 == [(25, "DualSense")]

    # Case 2: stale device index after sleep/wake
    calls_2 = []
    opened_2 = []

    def fake_find_2(preferred_name="", refresh=False):
        calls_2.append((preferred_name, refresh))
        return (25, "DualSense") if refresh else (9, "DualSense")

    out_2 = vcm_audio.VCMAudioOutput()
    monkeypatch.setattr(vcm_audio, "find_dualsense_audio_device", fake_find_2)
    monkeypatch.setattr(out_2, "_try_open", lambda idx, lbl: opened_2.append((idx, lbl)) or idx == 25)
    assert out_2._start_impl() is True
    assert calls_2 == [("", False), ("", True)]
    assert opened_2 == [(9, "DualSense"), (25, "DualSense")]

