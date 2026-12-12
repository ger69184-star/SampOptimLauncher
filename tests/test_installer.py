"""Тесты установки/удаления компонентов (локальные архивы, без сети)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from sampoptim import github
from sampoptim.catalog import Catalog
from sampoptim.installer import InstallError, InstallManager, _is_excluded


@pytest.fixture()
def catalog() -> Catalog:
    return Catalog.load()


@pytest.fixture()
def game_dir(fake_game_dir: Path) -> Path:
    return fake_game_dir


def make_source_zip(path: Path, files: dict[str, bytes], top: str = "repo-main") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(f"{top}/{name}", content)
    return path


@pytest.fixture()
def local_zip(tmp_path: Path) -> Path:
    """Архив, имитирующий zip репозитория: файлы + папка moonloader."""
    return make_source_zip(
        tmp_path / "www" / "repo.zip",
        {
            "MoonLoader.asi": b"ASI",
            "lua51.dll": b"LUA",
            "vorbisFile.dll": b"LOADER1",
            "vorbisHooked.dll": b"LOADER2",
            "SAMPFUNCS.asi": b"SF",
            "moonloader/keep.lua": b"-- keep",
            "moonloader/(for developers)/dev.lua": b"-- dev",
            "moonloader/luarocks/rock.lua": b"-- rock",
        },
    )


@pytest.fixture()
def manager(game_dir: Path, catalog: Catalog, local_zip: Path,
            tmp_path: Path, monkeypatch) -> InstallManager:
    """Менеджер, у которого github_zip перенаправлён на локальный файл."""
    file_url = local_zip.as_uri()

    def fake_zip_url(self, item):
        return file_url

    monkeypatch.setattr(InstallManager, "_zip_url", fake_zip_url)
    return InstallManager(
        game_dir, catalog,
        manifest_path=tmp_path / "installed.json",
        backup_root=tmp_path / "backups",
    )


# ---------------------------------------------------------------------------
# Логика исключений путей
# ---------------------------------------------------------------------------

class TestExcludes:
    def test_prefix_match(self):
        assert _is_excluded("luarocks/foo.lua", ["luarocks"])
        assert _is_excluded("fixes/native/x.c", ["fixes/native"])
        assert not _is_excluded("fixes/crash.dll", ["fixes/native"])

    def test_first_segment_match(self):
        assert _is_excluded("(for developers)/a.txt", ["(for developers)"])
        assert not _is_excluded("lib/fixes/a.txt", ["(for developers)"])

    def test_empty_rule_ignored(self):
        assert not _is_excluded("a.txt", ["", "  "])


# ---------------------------------------------------------------------------
# Установка
# ---------------------------------------------------------------------------

class TestInstall:
    def test_install_creates_files(self, manager: InstallManager, game_dir: Path):
        report = manager.install("moonloader", with_dependencies=True)
        assert report.ok, report.message
        assert (game_dir / "MoonLoader.asi").read_bytes() == b"ASI"
        assert (game_dir / "lua51.dll").exists()
        assert (game_dir / "vorbisFile.dll").exists()
        assert (game_dir / "moonloader" / "keep.lua").exists()
        # Папки-исключения не скопированы.
        assert not (game_dir / "moonloader" / "(for developers)").exists()
        assert not (game_dir / "moonloader" / "luarocks").exists()

    def test_dependencies_installed_first(self, manager: InstallManager,
                                         game_dir: Path, local_zip: Path,
                                         catalog: Catalog, tmp_path: Path,
                                         monkeypatch):
        # Делаем компонент 'fixes' зависимым только от moonloader для теста.
        item = catalog.component("fixes")
        item.data["requires"] = ["moonloader"]
        report = manager.install("fixes")
        assert report.ok, report.message
        assert manager.is_installed("asi-loader")
        assert manager.is_installed("moonloader")
        assert manager.is_installed("fixes")

    def test_manifest_records_files(self, manager: InstallManager):
        manager.install("sampfuncs", with_dependencies=True)
        files = manager.installed_files("sampfuncs")
        assert any(f.endswith("SAMPFUNCS.asi") for f in files)
        assert manager.is_installed("asi-loader")

    def test_overwrite_false_keeps_user_file(self, manager: InstallManager,
                                             game_dir: Path):
        # Пользовательский скрипт в moonloader/ не должен затираться.
        target = game_dir / "moonloader" / "keep.lua"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("-- my own version", encoding="utf-8")
        manager.install("moonloader")
        assert target.read_text(encoding="utf-8") == "-- my own version"

    def test_overwrites_with_backup(self, manager: InstallManager, game_dir: Path):
        original = game_dir / "vorbisFile.dll"
        original.write_bytes(b"ORIGINAL GAME DLL")
        manager.install("asi-loader")
        assert original.read_bytes() == b"LOADER1"
        # Бэкап содержит оригинал.
        backups = list((manager.backup_root / "asi-loader").glob("*"))
        assert backups, "бэкап не создан"
        assert backups[0].read_bytes() == b"ORIGINAL GAME DLL"

    def test_reinstall_is_idempotent(self, manager: InstallManager, game_dir: Path):
        manager.install("asi-loader")
        first = manager.installed_files("asi-loader")
        manager.install("asi-loader")
        second = manager.installed_files("asi-loader")
        assert sorted(first) == sorted(second)  # без дублей

    def test_install_missing_component(self, manager: InstallManager):
        report = manager.install("no-such-component", with_dependencies=False)
        assert report.ok is False

    def test_install_bundled_script(self, manager: InstallManager, game_dir: Path):
        # Компонент sampoptim ставит bundled-файл (lua/sampoptim.lua).
        report = manager.install("sampoptim", with_dependencies=False)
        assert report.ok, report.message
        script = game_dir / "moonloader" / "sampoptim.lua"
        assert script.is_file()
        content = script.read_text(encoding="utf-8")
        assert "sampoptim" in content
        assert "0xB7B1D0" in content  # адрес FarClip на месте

    def test_path_traversal_blocked(self, manager: InstallManager):
        with pytest.raises(InstallError):
            manager._target("../outside.txt")

    def test_zip_url_github_tag(self, catalog: Catalog, monkeypatch):
        monkeypatch.setattr(github, "latest_release",
                            lambda repo: {"tag_name": "v9.9.9"})
        item = catalog.component("fixes")
        url = InstallManager._zip_url(InstallManager.__new__(InstallManager), item)
        assert "v9.9.9" in url
        assert url.startswith("https://codeload.github.com/akacross/fixes/zip/")


# ---------------------------------------------------------------------------
# Удаление
# ---------------------------------------------------------------------------

class TestUninstall:
    def test_uninstall_restores_backup(self, manager: InstallManager,
                                       game_dir: Path):
        original = game_dir / "vorbisFile.dll"
        original.write_bytes(b"ORIGINAL")
        manager.install("asi-loader")
        assert original.read_bytes() == b"LOADER1"
        report = manager.uninstall("asi-loader")
        assert report.ok
        assert original.read_bytes() == b"ORIGINAL"
        assert not manager.is_installed("asi-loader")

    def test_uninstall_deletes_new_files(self, manager: InstallManager,
                                         game_dir: Path):
        manager.install("sampfuncs", with_dependencies=True)
        target = game_dir / "SAMPFUNCS.asi"
        assert target.exists()
        manager.uninstall("sampfuncs")
        assert not target.exists()
        # Зависимость НЕ трогается.
        assert manager.is_installed("asi-loader")

    def test_uninstall_missing(self, manager: InstallManager):
        report = manager.uninstall("cleo")
        assert report.ok is False

    def test_uninstall_all(self, manager: InstallManager, game_dir: Path):
        manager.install("moonloader", with_dependencies=True)
        manager.install("sampfuncs")
        reports = manager.uninstall_all()
        assert len(reports) >= 3
        assert manager.installed_ids() == []
        # Ключевые файлы удалены, бэкапы восстановлены/удалены.
        assert not (game_dir / "MoonLoader.asi").exists()
        assert not (game_dir / "moonloader" / "keep.lua").exists()
        assert not (manager.backup_root / "asi-loader").exists()

    def test_manifest_persists(self, game_dir: Path, catalog: Catalog,
                               local_zip: Path, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(InstallManager, "_zip_url",
                            lambda self, item: local_zip.as_uri())
        manifest = tmp_path / "installed.json"
        m1 = InstallManager(game_dir, catalog, manifest_path=manifest,
                            backup_root=tmp_path / "backups")
        m1.install("asi-loader")
        m2 = InstallManager(game_dir, catalog, manifest_path=manifest,
                            backup_root=tmp_path / "backups")
        assert m2.is_installed("asi-loader")

    def test_no_empty_dirs_left(self, manager: InstallManager, game_dir: Path):
        manager.install("asi-loader")
        manager.uninstall("asi-loader")
        # scripts/ мог появиться из entries — после удаления не должен быть пуст
        scripts = game_dir / "scripts"
        if scripts.exists():
            assert any(scripts.iterdir()), "остался пустой каталог scripts"


# ---------------------------------------------------------------------------
# Интеграция с настоящим GitHub (сеть в песочнице разрешена)
# ---------------------------------------------------------------------------

class TestLiveGitHubInstall:
    """Реальная установка компонента из GitHub (один раз, ~20 МБ)."""

    @pytest.mark.slow
    def test_install_moonloader_from_real_repo(self, tmp_path: Path):
        # Preflight: если GitHub недоступен из окружения — тест скипается
        # (в CI сеть есть, здесь проверяется именно доступность).
        import urllib.request
        try:
            urllib.request.urlopen(
                "https://api.github.com/rate_limit", timeout=10).read()
        except OSError as exc:
            pytest.skip(f"GitHub недоступен из окружения: {exc}")

        game = tmp_path / "game"
        game.mkdir()
        (game / "gta_sa.exe").write_bytes(b"MZ")
        (game / "samp.exe").write_bytes(b"MZ")
        catalog = Catalog.load()
        manager = InstallManager(
            game, catalog,
            manifest_path=tmp_path / "installed.json",
            backup_root=tmp_path / "backups",
        )
        report = manager.install("moonloader", with_dependencies=True)
        assert report.ok, report.message
        assert (game / "MoonLoader.asi").stat().st_size > 1_000_000
        assert (game / "lua51.dll").exists()
        assert (game / "vorbisFile.dll").exists()


class TestPermissionHint:
    def test_permission_error_gives_admin_hint(self, manager: InstallManager,
                                               monkeypatch):
        """Папка игры без прав на запись → понятная подсказка, а не стек."""
        def boom(*_a, **_k):
            raise PermissionError(13, "access denied")
        monkeypatch.setattr("sampoptim.installer.download_zip", boom)
        report = manager.install("asi-loader")
        assert not report.ok
        assert "администратор" in report.message


class TestConsistencyWarnings:
    """Моды установлены не полностью — возвращаем понятные подсказки."""

    def test_missing_dependency_reported(self, tmp_path):
        import json

        from sampoptim.catalog import Catalog
        from sampoptim.installer import consistency_warnings
        manifest = tmp_path / "installed.json"
        manifest.write_text(json.dumps({"components": {"sampfuncs": {}}}),
                            encoding="utf-8")
        warns = consistency_warnings(tmp_path, Catalog.load(), manifest)
        assert warns, "ожидалось предупреждение о нехватке CLEO"
        assert any("SAMPFUNCS" in w for w in warns)
        assert any("CLEO" in w for w in warns)

    def test_complete_install_silent(self, tmp_path):
        import json

        from sampoptim.catalog import Catalog
        from sampoptim.installer import consistency_warnings
        manifest = tmp_path / "installed.json"
        manifest.write_text(json.dumps({"components": {
            "asi-loader": {}, "cleo": {}, "sampfuncs": {}}}),
            encoding="utf-8")
        assert consistency_warnings(tmp_path, Catalog.load(), manifest) == []
