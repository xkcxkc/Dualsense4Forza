"""验证遥测协议、UDP 转发以及 CSV 录制和回放。"""

from __future__ import annotations

import codecs
import csv
import os
import socket
import struct
import subprocess
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace

import pytest

from modules.telemetry import (
    CSV_COLUMNS,
    DASH_PACKET_SIZE,
    SLED_PACKET_SIZE,
    CSVReplaySource,
    GameProcessWatcher,
    TelemetryFrame,
    TelemetryRecorder,
    UDPForwarder,
    UDPListener,
    csv_row_to_frame,
    frame_to_csv_row,
    pack_dash_packet,
    parse_dash_packet,
    parse_target,
    read_csv_frames,
)
from modules.telemetry import process_watch


@pytest.fixture
def recording_dir():
    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
        yield Path(directory)


def test_dash_packet_round_trip():
    assert SLED_PACKET_SIZE == 232
    assert DASH_PACKET_SIZE == 331
    assert len(CSV_COLUMNS) == 90

    frame = TelemetryFrame(
        is_race_on=True,
        timestamp_ms=42,
        wheel_on_rumble_strip_fl=1.0,
        wheel_on_rumble_strip_fr=0.0,
        wheel_on_rumble_strip_rl=1.0,
        wheel_on_rumble_strip_rr=0.0,
        speed_ms=25.0,
        steer=-87,
        lap_number=513,
        track_ordinal=1234,
    )
    data = pack_dash_packet(frame)
    assert len(data) == 331
    assert struct.unpack_from("<4i", data, 116) == (1, 0, 1, 0)
    assert struct.unpack_from("<f", data, 244) == (25.0,)
    assert struct.unpack_from("<H", data, 300) == (513,)
    assert struct.unpack_from("<b", data, 308) == (-87,)
    assert struct.unpack_from("<i", data, 327) == (1234,)
    parsed = parse_dash_packet(data)
    assert parsed == frame
    assert isinstance(parsed.wheel_on_rumble_strip_fl, float)
    assert parsed.speed_kmh == pytest.approx(90.0)


def test_rumble_strip_int32_and_legacy_csv_compat():
    buf = bytearray(pack_dash_packet(TelemetryFrame(is_race_on=True)))
    struct.pack_into("<4i", buf, 116, 1, 0, 1, 0)
    parsed = parse_dash_packet(bytes(buf))
    assert (
        parsed.wheel_on_rumble_strip_fl,
        parsed.wheel_on_rumble_strip_fr,
        parsed.wheel_on_rumble_strip_rl,
        parsed.wheel_on_rumble_strip_rr,
    ) == (1.0, 0.0, 1.0, 0.0)
    legacy = csv_row_to_frame({
        "IsRaceOn": "1",
        "WheelOnRumbleStripFrontLeft": "1.401298464324817e-45",
        "WheelOnRumbleStripFrontRight": "0.0",
        "WheelOnRumbleStripRearLeft": "1.0",
        "WheelOnRumbleStripRearRight": "0",
    })
    assert (
        legacy.wheel_on_rumble_strip_fl,
        legacy.wheel_on_rumble_strip_fr,
        legacy.wheel_on_rumble_strip_rl,
        legacy.wheel_on_rumble_strip_rr,
    ) == (1.0, 0.0, 1.0, 0.0)


@pytest.mark.parametrize(
    ("spec", "expected"),
    [("127.0.0.1:8000", ("127.0.0.1", 8000)), ("[::1]:8000", ("::1", 8000))],
)
def test_parse_target(spec, expected):
    assert parse_target(spec) == expected


def test_udp_forwards_all_datagrams_and_returns_latest_valid_packet(caplog):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as downstream, socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as sender:
        downstream.bind(("127.0.0.1", 0))
        downstream.settimeout(1.0)
        forwarder = UDPForwarder([f"127.0.0.1:{downstream.getsockname()[1]}"])
        try:
            with UDPListener("127.0.0.1", 0, timeout=0.05, forwarder=forwarder) as listener:
                assert listener.sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF) >= 65536
                destination = ("127.0.0.1", listener.port)
                packets = [pack_dash_packet(TelemetryFrame(timestamp_ms=i)) for i in range(4)]
                datagrams = [packets[0], b"bad", packets[1], packets[2], b"bad"]
                for data in datagrams:
                    sender.sendto(data, destination)

                latest, address = listener.recv_latest()
                assert latest == packets[2]
                assert address[1] == sender.getsockname()[1]
                assert [downstream.recvfrom(65536)[0] for _ in datagrams] == datagrams
                assert len([record for record in caplog.records if record.args == (3, 331)]) == 1
                assert listener.recv_latest() == (None, None)
                sender.sendto(packets[3], destination)
                frame, _ = listener.recv_frame()
                assert frame.timestamp_ms == 3
        finally:
            forwarder.close()


def test_process_watcher_caches_background_scan(monkeypatch):
    scan_started, release_scan, scan_finished = Event(), Event(), Event()
    calls = []

    def process_iter(attrs):
        calls.append(attrs)
        scan_started.set()
        release_scan.wait(1.0)
        return [SimpleNamespace(info={"name": "ForzaMotorsport.EXE"})]

    class WatchingTest(GameProcessWatcher):
        def _poll(self):
            try:
                super()._poll()
            finally:
                scan_finished.set()

    monkeypatch.setattr(process_watch.psutil, "process_iter", process_iter)
    watcher = WatchingTest(poll_interval_s=2.0)
    try:
        assert watcher.is_game_running(now=5.0) is False
        assert scan_started.wait(1.0)
        assert watcher.is_game_running(now=5.5) is False
    finally:
        release_scan.set()
    assert scan_finished.wait(1.0)
    assert watcher.is_game_running(now=6.0) is True
    assert calls == [["name"]]


def test_process_watcher_matches_fm8_release_exe_substring(monkeypatch):
    class FakeProc:
        info = {"name": "forza_steamworks_release_final.exe"}

    monkeypatch.setattr(process_watch.psutil, "process_iter", lambda attrs: [FakeProc()])
    watcher = process_watch.GameProcessWatcher(poll_interval_s=0.0)
    watcher._poll()
    assert watcher._running is True


def test_udp_forwarder_skips_self_loop_target():
    forwarder = UDPForwarder(["127.0.0.1:8000", "127.0.0.1:8001"],
                             enabled=True, ignore_port=8000, ignore_host="127.0.0.1")
    try:
        assert len(forwarder._destinations) == 1
        assert forwarder._destinations[0][1][1] == 8001
    finally:
        forwarder.close()


def test_recorder_flushes_csv_and_discards_short_sessions(recording_dir):
    recorder = TelemetryRecorder(recording_dir, min_seconds=1)
    frame = TelemetryFrame(is_race_on=True, car_ordinal=123, track_ordinal=456, speed_ms=23.5)
    recorder.push(TelemetryFrame(), now=0.0)
    assert not recorder.recording
    assert recorder.current_path is None
    recorder.push(frame, now=1.0)
    short = recorder.current_path
    assert recorder.recording and recorder.current_rows == 1
    recorder.push(frame, now=1.5)
    assert recorder.stop() is None
    assert not short.exists()

    recorder.push(frame, now=2.0)
    frame.timestamp_ms = 1100
    frame.lap_number = 1
    recorder.push(frame, now=3.1)
    recorder.flush()
    path = recorder.current_path
    assert recorder.current_rows == 2
    assert recorder.current_duration_s == pytest.approx(1.1)
    assert path.read_bytes().startswith(codecs.BOM_UTF8)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames) == CSV_COLUMNS
        assert [float(row["Speed"]) for row in reader] == [23.5, 23.5]
    assert recorder.stop() == path
    assert recorder.current_rows == 0
    for reader in (recorder, TelemetryRecorder(recording_dir)):
        session, = reader.recent_sessions()
        assert session.path == path
        assert session.filename == path.name
        assert session.started_at
        assert (session.car_ordinal, session.track_ordinal, session.rows, session.laps) == (123, 456, 2, 2)
        assert session.duration_s == pytest.approx(1.1)
        assert session.size_bytes == path.stat().st_size


def test_recorder_splits_on_idle_car_and_track_changes(recording_dir):
    recorder = TelemetryRecorder(recording_dir, min_seconds=0.5, idle_split_s=2.0)
    first = TelemetryFrame(is_race_on=True, car_ordinal=10, track_ordinal=20)
    recorder.push(first, now=0.0)
    recorder.push(first, now=1.0)
    first_path = recorder.current_path
    recorder.push(TelemetryFrame(), now=1.5)
    recorder.push(TelemetryFrame(), now=3.5)
    assert recorder.recording
    recorder.push(TelemetryFrame(), now=3.6)
    assert not recorder.recording

    recorder.push(first, now=4.0)
    recorder.push(first, now=5.0)
    second_path = recorder.current_path
    car_changed = TelemetryFrame(is_race_on=True, car_ordinal=11, track_ordinal=20)
    recorder.push(car_changed, now=5.1)
    assert recorder.current_rows == 1
    recorder.push(car_changed, now=6.0)
    track_changed = TelemetryFrame(is_race_on=True, car_ordinal=11, track_ordinal=21)
    recorder.push(track_changed, now=6.1)
    recorder.push(track_changed, now=7.0)
    last_path = recorder.close()
    sessions = recorder.recent_sessions()
    assert len({session.path for session in sessions}) == 4
    assert {first_path, second_path, last_path} <= {session.path for session in sessions}
    assert {(s.car_ordinal, s.track_ordinal) for s in sessions} == {(10, 20), (11, 20), (11, 21)}
    assert all(session.rows == 2 for session in sessions)
    assert recorder.recent_sessions(1) == sessions[:1]


def test_replay_pacing_seek_pause_and_loop(recording_dir):
    path = recording_dir / "replay.csv"
    frames = [
        TelemetryFrame(timestamp_ms=100, current_race_time=1.0),
        TelemetryFrame(timestamp_ms=200, current_race_time=1.1),
        TelemetryFrame(timestamp_ms=200, current_race_time=1.3),
        TelemetryFrame(timestamp_ms=200, current_race_time=1.3),
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        writer.writerows(map(frame_to_csv_row, frames))

    replay = CSVReplaySource()
    assert replay.load(path) == 4
    assert replay.loaded and replay.path == path and replay.frames == frames
    assert read_csv_frames(path, limit=2) == frames[:2]
    assert replay.next_frame(10.0) == frames[0]
    assert replay.next_frame(10.05) is None
    assert replay.progress == 0.25
    replay.set_paused(True)
    assert replay.paused and replay.next_frame(30.0) is None
    replay.set_paused(False)
    assert replay.next_frame(40.0) is None
    assert replay.next_frame(40.05) == frames[1]
    assert replay.next_frame(40.24) is None
    assert replay.next_frame(40.25) == frames[2]
    assert replay.next_frame(40.26) is None
    assert replay.next_frame(40.27) == frames[3]
    assert replay.progress == 1.0
    assert replay.next_frame(41.0) is None
    replay.set_loop(True)
    assert replay.next_frame(41.0) == frames[0]
    replay.seek(1)
    replay.set_speed(2.0)
    assert replay.speed == 2.0 and replay.index == 1
    assert replay.next_frame(50.0) == frames[1]
    assert replay.next_frame(50.09) is None
    assert replay.next_frame(50.1) == frames[2]
    replay.close()
    assert not replay.loaded and replay.path is None and replay.progress == 0.0


def test_real_csv_round_trip(recording_dir):
    source = Path("D:/Downloads/Forza_Telemetry_20260530_221007.csv")
    if not source.is_file():
        pytest.skip("真实遥测 CSV 不存在")
    with source.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames) == CSV_COLUMNS
        frames = list(islice((csv_row_to_frame(row) for row in reader if row["IsRaceOn"] == "1"), 2000))
    assert len(frames) == 2000

    recorder = TelemetryRecorder(recording_dir, min_seconds=1.0)
    start = frames[0].timestamp_ms
    for frame in frames:
        recorder.push(frame, now=((frame.timestamp_ms - start) % (1 << 32)) / 1000)
    recorder.stop()
    sessions = recorder.recent_sessions()
    assert sum(session.rows for session in sessions) == len(frames)
    for session in sessions:
        with session.path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            assert tuple(reader.fieldnames) == CSV_COLUMNS
            assert sum(1 for _ in reader) == session.rows

    python = Path("D:/Anaconda/python.exe")
    analyzer = Path("D:/fh6 vibration/telemetry_analyzer.py")
    if python.is_file() and analyzer.is_file():
        script = (
            "import runpy, sys; "
            "load_data = runpy.run_path(sys.argv[1])['load_data']; "
            "data = load_data(sys.argv[2], car_ordinal=int(sys.argv[3])); "
            "assert len(data) == int(sys.argv[4]); "
            "assert (data['Speed_kmh'] == data['Speed'] * 3.6).all()"
        )
        environment = os.environ.copy()
        environment["PATH"] = os.pathsep.join(
            [str(python.parent / "Library" / "bin"), str(python.parent), environment.get("PATH", "")]
        )
        for session in sessions:
            result = subprocess.run(
                [str(python), "-B", "-c", script, str(analyzer), str(session.path),
                 str(session.car_ordinal), str(session.rows)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=environment, timeout=30,
            )
            assert result.returncode == 0, result.stdout + result.stderr
