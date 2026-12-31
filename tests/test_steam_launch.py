"""Unit tests for silent Steam launch wrapper and start_silent.vbs passthrough."""
from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import Mock

import steam_launch


def test_build_steam_launch_option_quotes_and_command(tmp_path):
    opt = steam_launch.build_steam_launch_option(tmp_path)
    wscript = steam_launch._wscript_path()
    assert opt == f'"{wscript}" "{tmp_path / "start_silent.vbs"}" %command%'
    exe = opt.split('"')[1]
    assert Path(exe).is_absolute()
    if steam_launch.sys.platform == "win32":
        assert Path(exe).is_file()


def test_normalize_game_argv_strips_outer_quotes_only():
    assert steam_launch.normalize_game_argv([]) == []
    assert steam_launch.normalize_game_argv(['"C:\\Games\\FM8\\forza.exe"', "-dx12"]) == [
        r"C:\Games\FM8\forza.exe",
        "-dx12",
    ]
    assert steam_launch.normalize_game_argv(["'C:\\Games\\FM8\\forza.exe'", "--flag"]) == [
        r"C:\Games\FM8\forza.exe",
        "--flag",
    ]


def test_main_detaches_companion_with_breakaway_fallback_and_waits_game(tmp_path, monkeypatch):
    game_dir = tmp_path / "Forza Motorsport"
    game_dir.mkdir()
    game_exe = game_dir / "forza_steamworks_release_final.exe"
    game_exe.write_bytes(b"")
    (tmp_path / "main.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(steam_launch, "ROOT", tmp_path)
    monkeypatch.setattr(steam_launch.sys, "platform", "win32")

    calls = []
    fake_proc = Mock()
    fake_proc.wait.return_value = 7

    def fake_popen(cmd, **kwargs):
        calls.append((cmd, kwargs))
        # Simulate job breakaway denied on first attempt
        if len(calls) == 1:
            raise PermissionError("job breakaway denied")
        return fake_proc

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    rc = steam_launch.main([f'"{game_exe}"', "-silent"])
    assert rc == 7
    assert len(calls) == 3

    # First two calls attempt companion launch with breakaway then fallback flags
    comp_cmd_1, comp_kw_1 = calls[0]
    comp_cmd_2, comp_kw_2 = calls[1]
    assert comp_cmd_1[-2:] == [str(tmp_path / "main.py"), "--minimized"]
    assert comp_kw_1["creationflags"] & steam_launch._CREATE_BREAKAWAY_FROM_JOB
    assert comp_cmd_2[-2:] == [str(tmp_path / "main.py"), "--minimized"]
    assert not (comp_kw_2["creationflags"] & steam_launch._CREATE_BREAKAWAY_FROM_JOB)
    assert comp_kw_2["creationflags"] & steam_launch._CREATE_NO_WINDOW
    assert comp_kw_2["creationflags"] & steam_launch._CREATE_NEW_PROCESS_GROUP
    assert comp_kw_2["cwd"] == str(tmp_path)

    # Third call runs the actual game inside its own directory
    game_cmd, game_kw = calls[2]
    assert game_cmd == [str(game_exe), "-silent"]
    assert game_kw["cwd"] == str(game_dir)


def test_main_launches_game_even_if_companion_fails_and_handles_no_args(tmp_path, monkeypatch):
    game_exe = tmp_path / "game.exe"
    game_exe.write_bytes(b"")
    monkeypatch.setattr(steam_launch, "launch_companion_silent", Mock(side_effect=OSError("boom")))
    fake_proc = Mock()
    fake_proc.wait.return_value = 0
    popen = Mock(return_value=fake_proc)
    monkeypatch.setattr(subprocess, "Popen", popen)

    assert steam_launch.main([str(game_exe)]) == 0
    popen.assert_called_once_with([str(game_exe)], cwd=str(tmp_path))

    popen.reset_mock()
    assert steam_launch.main([]) == 0
    popen.assert_not_called()


def test_start_silent_vbs_has_command_passthrough():
    vbs = Path(__file__).resolve().parents[1] / "start_silent.vbs"
    text = vbs.read_text(encoding="utf-8")
    assert "On Error Resume Next" in text
    assert "On Error GoTo 0" in text
    assert "--minimized" in text
    assert "WScript.Arguments" in text
    assert "shell.Run gameCmd, 1, True" in text
