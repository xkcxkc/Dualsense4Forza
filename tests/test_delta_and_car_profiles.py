"""Tests for live DeltaTracker PB cache and per-car auto-tuning profiles."""
from __future__ import annotations

import json
from pathlib import Path
from queue import Empty, Queue
from time import monotonic, sleep
from unittest.mock import Mock

from modules.config import car_profiles, paths, preferences
from modules.config.settings import Settings
from modules.engine import RuntimeEngine
from modules.telemetry import DeltaTracker, TelemetryFrame


def _drive_lap(tracker: DeltaTracker, lap_num: int, lap_time_s: float, dist_offset: float,
               lap_len_m: float = 1200.0, frames: int = 240, rewind_at: int | None = None,
               track: int = 251, car: int = 3919, pi: int = 838):
    deltas = []
    for i in range(frames):
        frac = i / max(1, frames - 1)
        ct = frac * lap_time_s
        d = dist_offset + frac * lap_len_m
        if rewind_at is not None and i == rewind_at:
            # Simulate rewind back 10 frames (~4s)
            rb = i - 10
            f_rw = TelemetryFrame(
                is_race_on=True, track_ordinal=track, car_ordinal=car,
                car_performance_index=pi, lap_number=lap_num,
                current_lap_time=(rb / max(1, frames - 1)) * lap_time_s,
                distance_traveled=dist_offset + (rb / max(1, frames - 1)) * lap_len_m,
                speed_ms=30.0,
            )
            tracker.update(f_rw)
        f = TelemetryFrame(
            is_race_on=True, track_ordinal=track, car_ordinal=car,
            car_performance_index=pi, lap_number=lap_num,
            current_lap_time=ct, distance_traveled=d, speed_ms=35.0,
        )
        deltas.append(tracker.update(f))
    # Cross finish line to finalize lap
    f_end = TelemetryFrame(
        is_race_on=True, track_ordinal=track, car_ordinal=car,
        car_performance_index=pi, lap_number=lap_num + 1,
        current_lap_time=0.02, last_lap_time=lap_time_s,
        distance_traveled=dist_offset + lap_len_m + 1.0, speed_ms=40.0,
    )
    tracker.update(f_end)
    return deltas


def test_delta_tracker_pb_live_delta_and_rewind(tmp_path):
    cache = tmp_path / "lap_ref.json"
    tracker = DeltaTracker(cache_path=cache)

    # Standing start countdown on Lap 0
    for _ in range(3):
        tracker.update(TelemetryFrame(
            is_race_on=True, track_ordinal=251, car_ordinal=3919, car_performance_index=838,
            lap_number=0, current_lap_time=0.0, distance_traveled=-1200.0,
        ))
    assert tracker.get_reference(251, 3919, 838) is None

    # Lap 0 finishes cleanly at 60.0s -> saved as PB
    _drive_lap(tracker, lap_num=0, lap_time_s=60.0, dist_offset=0.0)
    ref = tracker.get_reference(251, 3919, 838)
    assert ref is not None and abs(ref.lap_time_s - 60.0) < 0.05
    assert cache.is_file()

    # Lap 1 faster (55.0s) -> mid-lap delta must be negative, then PB updates to 55.0s
    d_fast = _drive_lap(tracker, lap_num=1, lap_time_s=55.0, dist_offset=1201.0)
    assert d_fast[120].has_ref and d_fast[120].delta_s < -1.5
    assert abs(tracker.get_reference(251, 3919, 838).lap_time_s - 55.0) < 0.05

    # Lap 2 even faster (45.0s) BUT contains a rewind -> must NOT overwrite PB!
    d_rw = _drive_lap(tracker, lap_num=2, lap_time_s=45.0, dist_offset=2402.0, rewind_at=100)
    assert any(st.rewound_this_lap for st in d_rw)
    assert abs(tracker.get_reference(251, 3919, 838).lap_time_s - 55.0) < 0.05

    # Reload from disk cache preserves PB
    reloaded = DeltaTracker(cache_path=cache)
    assert abs(reloaded.get_reference(251, 3919, 838).lap_time_s - 55.0) < 0.05


def test_delta_tracker_seed_from_real_hockenheim(tmp_path):
    csv_path = Path("data/recordings/Forza_Telemetry_20261230_215822.csv")
    if not csv_path.is_file():
        return
    cache = tmp_path / "lap_ref.json"
    tracker = DeltaTracker(cache_path=cache)
    assert tracker.seed_from_csv(csv_path) is True
    ref = tracker.get_reference(251, 3919, 838)
    assert ref is not None
    assert 90.0 <= ref.lap_time_s <= 93.0
    assert ref.lap_length_m > 3000.0


def test_car_profiles_crud_and_runtime_auto_switch(tmp_path, monkeypatch):
    prefs_path = tmp_path / "prefs.json"
    car_path = tmp_path / "car_profiles.json"
    dyno_path = tmp_path / "dyno.json"
    delta_path = tmp_path / "lap_ref.json"
    monkeypatch.setattr(paths, "PREFS_PATH", prefs_path)
    monkeypatch.setattr(paths, "CAR_PROFILES_PATH", car_path)
    monkeypatch.setattr(paths, "CAR_DYNO_CACHE", dyno_path)
    monkeypatch.setattr(paths, "LAP_REF_CACHE", delta_path)

    base = Settings(macro_gain=1.0, l2_prelock_start=0.68, recordings_dir=str(tmp_path / "rec"), auto_record=False)
    preferences.save(base, prefs_path)

    car_a = Settings(macro_gain=1.45, l2_prelock_start=0.55)
    car_profiles.save_car(3919, car_a, car_path)
    assert car_profiles.list_car_ordinals(car_path) == [3919]
    assert car_profiles.get_car(3919, car_path)["macro_gain"] == 1.45
    assert json.loads(prefs_path.read_text(encoding="utf-8"))["profiles"]["Default"]["macro_gain"] == 1.0

    class FakeListener:
        def __init__(self):
            self.q = Queue()

        def recv_frame(self):
            try:
                return self.q.get(timeout=0.02), None
            except Empty:
                return None, None

        def close(self):
            pass

    listener = FakeListener()
    hid = Mock(connected=True, transport="USB", dev_serial="test")
    audio = Mock(running=True, mode="shared", device_label="test")
    watcher = Mock()
    watcher.is_game_running.return_value = False
    engine = RuntimeEngine(base, hid, audio, watcher, lambda: listener)

    def wait_for(pred):
        end = monotonic() + 3.0
        while not pred():
            assert monotonic() < end
            sleep(0.01)

    engine.start()
    try:
        # Drive Car 3919 -> auto-loads override
        listener.q.put(TelemetryFrame(is_race_on=True, car_ordinal=3919, track_ordinal=251, speed_ms=20.0))
        wait_for(lambda: engine.get_snapshot().active_car_ordinal == 3919)
        assert base.macro_gain == 1.45
        assert base.l2_prelock_start == 0.55
        assert engine.get_snapshot().car_profile_custom is True
        rev_a = engine.get_snapshot().settings_revision

        # Switch to Car 3239 (no override) -> restores base tuning
        listener.q.put(TelemetryFrame(is_race_on=True, car_ordinal=3239, track_ordinal=530, speed_ms=20.0))
        wait_for(lambda: engine.get_snapshot().active_car_ordinal == 3239)
        assert base.macro_gain == 1.0
        assert base.l2_prelock_start == 0.68
        assert engine.get_snapshot().car_profile_custom is False
        assert engine.get_snapshot().settings_revision > rev_a

        # Reset Car 3919 override removes it cleanly
        assert car_profiles.delete_car(3919, car_path) is True
        assert car_profiles.list_car_ordinals(car_path) == []
    finally:
        engine.stop()
