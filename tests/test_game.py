"""Тесты запуска игры, наблюдателя процессов и сигнала показа окна."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from sampoptim import game
from sampoptim.query import ServerInfo


class TestCommand:
    def test_full_command(self, fake_game_dir: Path):
        info = ServerInfo(ip="1.2.3.4", port=7777)
        cmd = game.build_samp_command(fake_game_dir, info, "Kolyan", "secret")
        assert cmd[0].endswith("samp.exe")
        assert cmd[1] == "1.2.3.4:7777"
        assert cmd[2:4] == ["-n", "Kolyan"]
        assert cmd[4:6] == ["-z", "secret"]

    def test_no_password_no_z(self, fake_game_dir: Path):
        info = ServerInfo(ip="1.2.3.4", port=7777)
        cmd = game.build_samp_command(fake_game_dir, info, "Player")
        assert "-z" not in cmd
        assert "-n" in cmd

    def test_singleplayer(self, fake_game_dir: Path):
        cmd = game.build_samp_command(fake_game_dir, None, "Player")
        assert len(cmd) == 3  # samp.exe -n Player
        assert cmd[1] == "-n"

    def test_launch_missing_exe(self, tmp_path: Path):
        with pytest.raises(FileNotFoundError):
            game.launch_game(tmp_path, None, "Player")

    def test_launch_actually_runs(self, fake_game_dir: Path, monkeypatch):
        # Подменяем samp.exe на скрипт-заглушку (POSIX).
        import sys
        if sys.platform == "win32":
            pytest.skip("скрипт-заглушка только для POSIX")
        stub = fake_game_dir / "samp.exe"
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(0o755)
        proc = game.launch_game(fake_game_dir, None, "Player")
        assert proc.wait(timeout=5) == 0


class TestShowRequest:
    def test_roundtrip(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(game, "show_request_path",
                            lambda: tmp_path / "show.request")
        assert game.pop_show_request() is False
        game.request_show()
        assert (tmp_path / "show.request").exists()
        assert game.pop_show_request() is True
        assert game.pop_show_request() is False


class TestGameWatcher:
    def test_game_appears_then_exits(self, monkeypatch):
        states = iter([False, False, True, True, False])
        monkeypatch.setattr(game, "is_game_running",
                            lambda process_names=None: next(states, False))
        fired = []
        watcher = game.GameWatcher(lambda: fired.append(1), interval=0.01,
                                   appear_timeout=1.0)
        watcher.start()
        deadline = time.time() + 3
        while not fired and time.time() < deadline:
            time.sleep(0.02)
        watcher.stop()
        assert fired == [1]

    def test_game_never_appears(self, monkeypatch):
        monkeypatch.setattr(game, "is_game_running",
                            lambda process_names=None: False)
        fired = []
        watcher = game.GameWatcher(lambda: fired.append(1), interval=0.01,
                                   appear_timeout=0.05)
        watcher.start()
        deadline = time.time() + 2
        while not fired and time.time() < deadline:
            time.sleep(0.02)
        watcher.stop()
        assert fired == [1]  # срабатывает сразу: игра не запустилась

    def test_stop_without_start(self):
        watcher = game.GameWatcher(lambda: None)
        watcher.stop()
        assert watcher.running is False


class TestProcessNames:
    def test_list_returns_set(self):
        names = game.list_process_names()
        assert isinstance(names, set)

    def test_is_game_running_with_given_set(self):
        assert game.is_game_running({"gta_sa.exe", "explorer.exe"}) is True
        assert game.is_game_running({"notepad.exe"}) is False
        assert game.is_samp_running({"samp.exe"}) is True


class TestPriorityAndMemory:
    def test_priority_noop_on_posix(self):
        if __import__("sys").platform == "win32":
            pytest.skip("только POSIX")
        assert game.set_idle_priority(True) is False

    def test_memory_positive(self):
        mb = game.current_memory_mb()
        assert mb >= 0


class TestCpuBoost:
    """CPU-буст: на POSIX всё безопасно не делается."""

    def test_boost_posix_noop(self):
        report = game.boost_game_process(1234)
        assert report == {"priority": False, "cores": ""}
        report = game.boost_running_game(timeout=0.05)
        assert report["priority"] is False and report["pid"] == 0

    def test_power_plan_posix_noop(self):
        assert game.switch_to_performance_power_plan() is None
        game.restore_power_plan()  # не падает

    def test_perf_mask_posix_none(self):
        assert game._performance_cpu_mask() is None

    def test_pids_for_names_posix_empty(self):
        assert game._pids_for_names({"gta_sa.exe"}) == []


class TestWatcherAppearedCallback:
    def test_on_game_appeared_fires_before_exit(self, monkeypatch):
        states = iter([False, True, True, False])
        monkeypatch.setattr(game, "is_game_running",
                            lambda process_names=None: next(states, False))
        appeared, exited = [], []
        watcher = game.GameWatcher(
            lambda: exited.append(1), interval=0.01, appear_timeout=1.0,
            on_game_appeared=lambda: appeared.append(1))
        watcher.start()
        deadline = time.time() + 3
        while not exited and time.time() < deadline:
            time.sleep(0.02)
        watcher.stop()
        assert appeared == [1]
        assert exited == [1]

    def test_on_game_appeared_exception_does_not_break(self, monkeypatch):
        states = iter([True, False])
        monkeypatch.setattr(game, "is_game_running",
                            lambda process_names=None: next(states, False))
        exited = []

        def boom():
            raise RuntimeError("намеренно")

        watcher = game.GameWatcher(
            lambda: exited.append(1), interval=0.01, appear_timeout=1.0,
            on_game_appeared=boom)
        watcher.start()
        deadline = time.time() + 3
        while not exited and time.time() < deadline:
            time.sleep(0.02)
        watcher.stop()
        assert exited == [1]  # падение буста не ломает наблюдатель
