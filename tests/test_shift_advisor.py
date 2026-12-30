"""功率曲线、实车回放和换挡提示回归测试。"""
import json
from pathlib import Path

import pytest

from modules.config.settings import Settings
from modules.physics import ShiftAdvisor
from modules.telemetry.packet import TelemetryFrame

CSV = Path(r"D:\Downloads\Forza_Telemetry_20260530_221007.csv")


@pytest.fixture
def cache(monkeypatch):
    # 在内存中模拟缓存文件，保留真实 CSV 的读取路径。
    files = {}
    path = Path("test-dyno.json")

    def read(p, **kwargs):
        if p not in files:
            raise FileNotFoundError
        return files[p]

    def replace(p, target):
        assert p != target and p.parent == target.parent
        files[target] = files.pop(p)

    with monkeypatch.context() as m:
        m.setattr(Path, "read_text", read)
        m.setattr(Path, "write_text", lambda p, data, **kw: files.update({p: data}))
        m.setattr(Path, "replace", replace)
        m.setattr(Path, "mkdir", lambda *args, **kw: None)
        yield path


def test_turbo_crossing(cache):
    advisor = ShiftAdvisor(cache)
    s = Settings(enable_shift_cue=False)

    def power(rpm):
        return 400000 + min(60 * (rpm - 5800), -95 * (rpm - 5800))

    for gear, ratio in [(2, 200), (3, 145)]:
        for rpm in range(3000, 7501, 100):
            f = TelemetryFrame(is_race_on=True, gear=gear, accel=255, rpm=rpm,
                               speed_ms=rpm / ratio, max_rpm=7600, power=power(rpm))
            for _ in range(5):
                advisor.update(f, s, 1 / 60)
    snap = advisor.get_snapshot(0, 0)
    shift = snap.gear_shift_rpms[2]
    assert snap.peak_power_rpm == 5800
    assert 6200 <= shift <= 7100
    assert power(shift) == pytest.approx(power(shift * 0.725))
    assert power(shift - 100) > power((shift - 100) * 0.725)
    advisor.save()
    assert ShiftAdvisor(cache).get_snapshot(0, 0) == snap


@pytest.mark.skipif(not CSV.is_file(), reason="缺少 FM8 实测文件")
def test_huracan_csv(cache):
    advisor = ShiftAdvisor(cache)
    assert advisor.seed_from_csv(CSV) >= 1
    snap = advisor.get_snapshot(3239, 824)
    assert 445 <= snap.peak_power_kw <= 465
    assert 8200 <= snap.peak_power_rpm <= 8600
    assert 9100 <= snap.observed_max_rpm <= 9450
    for gear in range(1, 6):
        assert 8800 <= snap.gear_shift_rpms[gear] <= min(9150, snap.observed_max_rpm)
    assert "3239:824" in json.loads(cache.read_text())
    assert ShiftAdvisor(cache).get_snapshot(3239, 824) == snap


def test_overrev_spike_and_false_early_guard(cache):
    advisor = ShiftAdvisor(cache)
    s = Settings(shift_lead_ms=200)
    # 构造 5800..7800 RPM 的正常全油门分箱，再注入单帧 7985 超转毛刺。
    for gear, ratio in [(2, 175), (3, 131)]:
        for rpm in range(5800, 7801, 200):
            f = TelemetryFrame(is_race_on=True, gear=gear, accel=255, rpm=rpm,
                               speed_ms=rpm / ratio, max_rpm=8500, power=430000)
            for _ in range(4):
                advisor.update(f, s, 1 / 60)
    advisor.update(TelemetryFrame(is_race_on=True, gear=2, accel=255, rpm=7985,
                                  speed_ms=7985 / 175, max_rpm=8500, power=400000), s, 1 / 60)
    snap = advisor.get_snapshot(0, 0)
    # 稳定分箱最高 7800 -> true_redline=7850 -> ceiling=7653.75，绝不被 7985 拉高到 7921。
    assert snap.gear_shift_rpms[2] <= 7700

    # 即使转速骤升推高 d_rpm_dt，低于 optimal * 0.88 时也绝不误触发。
    advisor.update(TelemetryFrame(is_race_on=True, gear=2, accel=255, rpm=5200,
                                  speed_ms=5200 / 175, max_rpm=8500, power=400000), s, 1 / 60)
    assert advisor.update(TelemetryFrame(is_race_on=True, gear=2, accel=255, rpm=6300,
                                         speed_ms=6300 / 175, max_rpm=8500, power=420000), s, 1 / 60) is None


def test_lead_and_latch(cache):
    advisor = ShiftAdvisor(cache)
    s = Settings(shift_lead_ms=150)
    f = TelemetryFrame(is_race_on=True, gear=3, max_rpm=8000, rpm=7800, accel=220)
    assert advisor.update(f, s, 0.1) is None
    f.gear, f.rpm = 2, 7200
    assert advisor.update(f, s, 0.1) is None
    f.rpm = 7400
    event = advisor.update(f, s, 0.1)
    assert event.triggered and event.rpm < event.optimal_rpm <= event.lead_rpm
    for rpm in (7600, 7700, 7100, 7700, 6500):
        f.rpm = rpm
        assert advisor.update(f, s, 0.1) is None
    f.rpm = 7600
    assert advisor.update(f, s, 0.1).triggered
    f.gear = 1
    assert advisor.update(f, s, 0.1).triggered


@pytest.mark.parametrize("bad", ["{", "[]", '{"1:2":{"reported":null}}'])
def test_corrupt_cache(cache, bad):
    cache.write_text(bad)
    assert ShiftAdvisor(cache).get_snapshot(1, 2).samples == 0
