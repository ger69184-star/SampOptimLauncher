"""Тесты запуска игры, наблюдателя процессов и сигнала показа окна."""

from __future__ import annotations

import sys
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
    """CPU-буст: на POSIX всё безопасно не делается.

    Платформа принудительно «posix»: на Windows-раннере эти вызовы
    реально трогают API (boost на pid 1234 — существующий процесс,
    powercfg — схему питания раннера) и тесты становились флаками.
    """

    def test_boost_posix_noop(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        report = game.boost_game_process(1234)
        assert report == {"priority": False, "cores": ""}
        report = game.boost_running_game(timeout=0.05)
        assert report["priority"] is False and report["pid"] == 0

    def test_power_plan_posix_noop(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        assert game.switch_to_performance_power_plan() is None
        game.restore_power_plan()  # не падает

    def test_perf_mask_posix_none(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        assert game._performance_cpu_mask() is None

    def test_pids_for_names_posix_empty(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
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


class TestPriorityConstants:
    """Регресс: BELOW_NORMAL = 0x4000 (0x80 — это HIGH, был баг)."""

    def test_constants(self):
        assert game.BELOW_NORMAL_PRIORITY_CLASS == 0x00004000
        assert game.NORMAL_PRIORITY_CLASS == 0x00000020
        assert game.HIGH_PRIORITY_CLASS == 0x00000080

    def test_set_idle_priority_passes_below_normal(self, monkeypatch):
        import ctypes
        import sys as _sys

        recorded: list[int] = []

        class _Kernel32:
            @staticmethod
            def OpenProcess(*_a, **_k):
                return 1

            @staticmethod
            def SetPriorityClass(_handle, value):
                recorded.append(value)
                return 1

            @staticmethod
            def CloseHandle(_handle):
                return 1

        class _Windll:
            kernel32 = _Kernel32()

        monkeypatch.setattr(_sys, "platform", "win32", raising=False)
        monkeypatch.setattr(ctypes, "windll", _Windll(), raising=False)
        assert game.set_idle_priority(True) is True
        assert recorded == [game.BELOW_NORMAL_PRIORITY_CLASS]
        assert game.set_idle_priority(False) is True
        assert recorded[-1] == game.NORMAL_PRIORITY_CLASS


class TestPowerPlanSwitch:
    """Регресс: успех powercfg определяется по returncode, не по stdout."""

    def test_switch_records_prev_even_with_empty_stdout(self, monkeypatch):
        import sys as _sys
        from types import SimpleNamespace

        commands: list[list[str]] = []

        def fake_run(cmd, **_kw):
            args = cmd[1:]
            commands.append(args)
            if args and args[0] == "/getactivescheme":
                return SimpleNamespace(
                    stdout="Схема: 381b4222-f694-41f0-9685-ff5bb260df2e",
                    returncode=0)
            if args and args[0] == "/list":
                return SimpleNamespace(
                    stdout="e9a42b02-d5df-448d-aa00-03f14749eb61 *",
                    returncode=0)
            # /setactive: exit 0 и ПУСТОЙ stdout — раньше считалось ошибкой
            return SimpleNamespace(stdout="", returncode=0)

        monkeypatch.setattr(_sys, "platform", "win32", raising=False)
        monkeypatch.setattr(game.subprocess, "run", fake_run)
        game._POWER_STATE.pop("prev_scheme", None)

        prev = game.switch_to_performance_power_plan()
        assert prev == "381b4222-f694-41f0-9685-ff5bb260df2e"
        assert game._POWER_STATE.get("prev_scheme") == prev

        game.restore_power_plan()
        assert "prev_scheme" not in game._POWER_STATE
        # после restore схема возвращена на прежний GUID
        assert any(c and c[0] == "/setactive"
                   and c[1] == "381b4222-f694-41f0-9685-ff5bb260df2e"
                   for c in commands)


class TestParsePcoreMask:
    """Регресс: P-ядра — это MAX EfficiencyClass (не 0, как было)."""

    @staticmethod
    def _entry(idx: int, eff: int, size: int = 32) -> bytes:
        buf = bytearray(size)
        buf[0:4] = size.to_bytes(4, "little")  # Size
        buf[4:8] = (0).to_bytes(4, "little")   # Type = CpuSet
        buf[14] = idx
        buf[18] = eff
        return bytes(buf)

    def test_hybrid_collects_max_class_cores(self):
        data = (self._entry(0, 1) + self._entry(1, 1)
                + self._entry(2, 0) + self._entry(3, 0))
        mask, hybrid = game.parse_pcore_mask(data)
        assert hybrid is True
        assert mask == 0b0011  # только P-ядра (класс 1)

    def test_non_hybrid_returns_none(self):
        data = self._entry(0, 0) + self._entry(1, 0)
        mask, hybrid = game.parse_pcore_mask(data)
        assert (mask, hybrid) == (None, False)

    def test_empty_buffer(self):
        assert game.parse_pcore_mask(b"") == (None, False)

    def test_three_tier_picks_highest(self):
        # P=2, E=1, LP-E=0 — берём только класс 2
        data = (self._entry(0, 2) + self._entry(1, 1) + self._entry(2, 0))
        mask, hybrid = game.parse_pcore_mask(data)
        assert hybrid is True and mask == 0b001


class TestResolveIpv4:
    """samp.exe парсит первый аргумент строго как IPv4 — домены разрешаем."""

    def test_ipv4_passthrough(self):
        assert game.resolve_ipv4("1.2.3.4") == "1.2.3.4"

    def test_hostname_resolved(self, monkeypatch):
        monkeypatch.setattr(game.socket, "gethostbyname",
                            lambda h: "9.9.9.9")
        assert game.resolve_ipv4("one.moster.ru") == "9.9.9.9"

    def test_hostname_failure_raises(self, monkeypatch):
        def boom(_host):
            raise OSError("nxdomain")
        monkeypatch.setattr(game.socket, "gethostbyname", boom)
        with pytest.raises(ValueError, match="разрешить"):
            game.resolve_ipv4("nope.invalid")

    def test_command_contains_resolved_ip(self, monkeypatch):
        monkeypatch.setattr(game.socket, "gethostbyname",
                            lambda h: "9.9.9.9")
        info = ServerInfo(ip="one.moster.ru", port=7777)
        cmd = game.build_samp_command(Path("/game"), info, "Nick")
        assert cmd[1] == "9.9.9.9:7777"
        assert cmd[2:4] == ["-n", "Nick"]


class TestValidateNickname:
    @pytest.mark.parametrize("nick", [
        "Player", "Kolyan_01", "A B", "x-y.z[1]", "  Okay  ",
    ])
    def test_valid(self, nick: str):
        assert game.validate_nickname(nick) is None

    @pytest.mark.parametrize("nick,part", [
        ("Колян", "латиниц"),        # кириллица — причина Unacceptable NickName
        ("Игрок1", "латиниц"),
        ("ab", "3 символ"),          # слишком короткий
        ("a" * 21, "20"),            # слишком длинный
        ("nick!", "латиниц"),        # недопустимый знак
        ("", "3 символ"),            # пустой
        ("   ", "3 символ"),         # один пробелы
    ])
    def test_invalid(self, nick: str, part: str):
        err = game.validate_nickname(nick)
        assert err is not None
        assert part in err
