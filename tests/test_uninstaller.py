"""Полнота удаления: lua-скрипт оптимизации, реестр, флаг remove_files."""

from __future__ import annotations

import sys
from pathlib import Path

from sampoptim import uninstaller


class TestRemoveOptimizerFiles:
    def test_removes_only_our_files(self, tmp_path: Path):
        game = tmp_path / "GTA San Andreas"
        moonloader = game / "moonloader"
        moonloader.mkdir(parents=True)
        (moonloader / "sampoptim.lua").write_text("-- ours", encoding="utf-8")
        (moonloader / "sampoptim_config.json").write_text("{}", encoding="utf-8")
        (moonloader / "other_script.lua").write_text("-- foreign", encoding="utf-8")

        uninstaller.remove_optimizer_files(game)

        assert not (moonloader / "sampoptim.lua").exists()
        assert not (moonloader / "sampoptim_config.json").exists()
        # Чужие скрипты пользователя не трогаем
        assert (moonloader / "other_script.lua").exists()

    def test_none_is_noop(self):
        uninstaller.remove_optimizer_files(None)


class TestRemoveUninstallEntry:
    def test_posix_noop(self):
        if sys.platform == "win32":
            return
        assert uninstaller.remove_uninstall_entry() is None


class TestStartFullUninstallFlags:
    def test_remove_files_false_skips_file_deletion(self, monkeypatch):
        spawned: list[Path] = []
        monkeypatch.setattr(
            uninstaller, "_spawn_self_delete",
            lambda target: spawned.append(target) or False)
        monkeypatch.setattr(uninstaller, "remove_data_dir", lambda: None)
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(uninstaller, "app_dir", lambda: Path("/nonexistent-app"))

        err = uninstaller.start_full_uninstall(None, object(), remove_files=False)
        assert err is None
        assert spawned == []  # файлы не удалялись — делает внешний unins000

    def test_remove_files_true_attempts_deletion(self, monkeypatch):
        spawned: list[Path] = []
        monkeypatch.setattr(
            uninstaller, "_spawn_self_delete",
            lambda target: spawned.append(target) or False)
        monkeypatch.setattr(uninstaller, "remove_data_dir", lambda: None)
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(uninstaller, "app_dir", lambda: Path("/nonexistent-app"))

        err = uninstaller.start_full_uninstall(None, object(), remove_files=True)
        assert spawned  # механизм удаления запускался
        # posix: self-delete невозможен → понятная ошибка вместо тишины
        assert err is not None


class TestRemoveDataDir:
    def test_keeps_config_json(self, tmp_path: Path, monkeypatch):
        """config.json (серверы, настройки) переживает удаление данных."""
        monkeypatch.setattr(uninstaller, "data_dir", lambda: tmp_path)
        (tmp_path / "config.json").write_text("{}", encoding="utf-8")
        (tmp_path / "instance.lock").write_text("1", encoding="utf-8")
        cache = tmp_path / "cache"
        cache.mkdir()
        (cache / "servers.json").write_text("[]", encoding="utf-8")

        uninstaller.remove_data_dir()

        assert (tmp_path / "config.json").exists(), "config.json нельзя удалять"
        assert not (tmp_path / "instance.lock").exists()
        assert not cache.exists(), "кэш должен удаляться"
