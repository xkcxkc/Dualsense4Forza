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
