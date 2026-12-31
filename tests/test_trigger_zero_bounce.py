"""校验分区帧、实车制动预警和左右握把隔离。"""
import csv
from pathlib import Path

import pytest

from modules.config.settings import Settings
from modules.physics import HapticsMapper, HapticState, ShiftCueEvent, TriggerMapper
from modules.telemetry.packet import TelemetryFrame, csv_row_to_frame

CSV = Path(r"D:\Downloads\Forza_Telemetry_20260530_221007.csv")
OFF = (5, ())


def strengths(params):
    assert len(params) == 10
    active = int.from_bytes(bytes(params[:2]), "little")
    packed = int.from_bytes(bytes(params[2:6]), "little")
    return [1 + ((packed >> (3 * i)) & 7) if active & (1 << i) else 0 for i in range(10)]


def test_pure_vcm():
    f = TelemetryFrame(is_race_on=True, speed_ms=40, brake=255, tire_slip_ratio_fl=-3)
    s = Settings(l2_mode="pure_vcm", l2_base_resistance=2)
    out = TriggerMapper().update(f, s)
    assert out.l2_frame == OFF and out.l2_label == "PURE_VCM"
    h = HapticsMapper().update(f, s, 0.016)
    assert h.micro_left > 0 == h.micro_right


def test_anti_bounce_sweep():
    mapper = TriggerMapper()
    s = Settings(l2_max_amp=5, brake_feedback_gain=1.5, l2_freq_lock=10)
    f = TelemetryFrame(is_race_on=True, speed_ms=40)
    seen = set()
    for brake in range(256):
        f.brake = brake
        for step in range(101):
            f.tire_slip_ratio_fr = -step / 20
            out = mapper.update(f, s)
            mode, params = out.l2_frame
            assert mode in (5, 0x21, 0x26)
            if mode == 5:
                assert not params
                continue
            assert max(strengths(params)) <= 2
            if mode == 0x26:
                seen.add(out.l2_label)
                assert params[8] >= 36
                assert brake >= 20
                if out.l2_label == "PRELOCK":
                    assert strengths(params) == [0, 0] + [1] * 8
                else:
                    assert strengths(params) == [2] * 10
    assert seen == {"PRELOCK", "LOCKUP"}


def test_default_l2_whisper_light_and_late_prelock():
    mapper, s = TriggerMapper(), Settings()
    base = dict(is_race_on=True, speed_ms=40, brake=200)

    out_off = mapper.update(TelemetryFrame(**base, tire_slip_ratio_fl=-0.75), s)
    assert out_off.l2_label == "OFF" and out_off.l2_frame == OFF

    out_pre = mapper.update(TelemetryFrame(**base, tire_slip_ratio_fl=-0.92), s)
    assert out_pre.l2_label == "PRELOCK"
    assert out_pre.l2_frame[0] == 0x26
    assert out_pre.l2_frame[1][8] == 58
    assert strengths(out_pre.l2_frame[1]) == [0, 0] + [1] * 8

    out_lock = mapper.update(TelemetryFrame(**base, tire_slip_ratio_fl=-1.25), s)
    assert out_lock.l2_label == "LOCKUP"
    assert out_lock.l2_frame[0] == 0x26
    assert out_lock.l2_frame[1][8] == 42
    assert strengths(out_lock.l2_frame[1]) == [1] * 10


@pytest.mark.skipif(not CSV.is_file(), reason="缺少 FM8 实测文件")
def test_braking_replay():
    mapper, s = TriggerMapper(), Settings()
    warnings = corners = 0
    with CSV.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            f = csv_row_to_frame(row)
            if (f.car_ordinal, f.car_performance_index) != (3239, 824):
                continue
            out = mapper.update(f, s)
            if not f.is_race_on or f.speed_kmh < 15:
                continue
            if out.l2_label == "PRELOCK":
                assert f.brake >= 20 and out.l2_frame[0] == 0x26
                warnings += 1
            if not f.brake and 0.8 <= max(f.tire_combined_slip_fl, f.tire_combined_slip_fr) <= 1.4:
                assert out.l2_frame == OFF
                corners += 1
    assert warnings > 0 and corners > 0


def test_traction_and_tap():
    mapper, s = TriggerMapper(), Settings(r2_shift_tap=True)
    f = TelemetryFrame(is_race_on=True, accel=200, speed_ms=30, drive_train=1,
                       tire_combined_slip_fl=1, tire_combined_slip_rl=1.1,
                       tire_slip_angle_rl=1, tire_slip_ratio_fr=2)
    assert mapper.update(f, s).r2_frame == OFF
    f.tire_combined_slip_rl = 1.4
    assert mapper.update(f, s).r2_label == "TRACTION_WARN"
    f.tire_combined_slip_rl = 2
    assert mapper.update(f, s).r2_label == "OVERSTEER"
    f.tire_combined_slip_rl = 1
    f.drive_train = 2
    assert mapper.update(f, s).r2_label == "WHEELSPIN"
    cue = ShiftCueEvent(True, 2, 7000, 7200, 7500, 1, 7300)
    k1 = mapper.update(f, s, 1.0, cue)
    assert k1.r2_label == "SHIFT_KICK" and k1.r2_frame[0] == 0x21 and k1.r2_intensity >= 5 / 8
    gap = mapper.update(f, s, 1.07)
    assert gap.r2_label == "SHIFT_GAP" and gap.r2_frame == OFF
    k2 = mapper.update(f, s, 1.12)
    assert k2.r2_label == "SHIFT_KICK" and k2.r2_frame[0] == 0x21 and k2.r2_intensity >= 5 / 8
    assert mapper.update(f, s, 1.17).r2_label == "WHEELSPIN"


def test_stereo_and_reset():
    mapper, s = HapticsMapper(), Settings()
    f = TelemetryFrame(is_race_on=True, speed_ms=40, wheel_on_rumble_strip_rl=0.6,
                       surface_rumble_fr=2.5, gear=2)
    h = mapper.update(f, s, 0.016)
    assert h.macro_left > 0 == h.macro_right
    assert h.micro_right > 0 == h.micro_left
    assert not h.impulses
    f.norm_suspension_travel_rr = 0.1
    f.gear = 3
    h = mapper.update(f, s, 0.016)
    impact, shift = h.impulses
    assert impact.kind == "impact" and impact.right > 0 == impact.left
    assert shift.kind == "shift_thump"
    f.is_race_on = False
    assert mapper.update(f, s, 0.016) == HapticState()
    f.is_race_on, f.gear = True, 1
    assert not mapper.update(f, s, 0.016).impulses


def test_gear_11_transition_single_shift_thump():
    mapper, s = HapticsMapper(), Settings()
    thumps = []
    for g in (2, 11, 11, 3):
        h = mapper.update(TelemetryFrame(is_race_on=True, speed_ms=40, gear=g), s, 0.016)
        thumps.append((g, sum(1 for im in h.impulses if im.kind == "shift_thump")))
    assert thumps == [(2, 0), (11, 0), (11, 0), (3, 1)]
