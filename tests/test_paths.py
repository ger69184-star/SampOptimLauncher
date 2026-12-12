"""Steam-библиотеки (libraryfolders.vdf) и автопоиск каталога игры."""

from __future__ import annotations

import sys
from pathlib import Path

from sampoptim.paths import _drive_gta_candidates, find_game_dir, steam_library_paths


def _mk_gta(root: Path) -> Path:
    gta = root / "steamapps" / "common" / "Grand Theft Auto San Andreas"
    gta.mkdir(parents=True)
    (gta / "gta_sa.exe").write_bytes(b"MZ fake gta")
    return gta


def _vdf_with_path(value: str) -> str:
    return '"libraryfolders"\n{\n\t"1"\n\t{\n\t\t"path"\t\t"' + value + '"\n\t}\n}\n'


class TestSteamLibraries:
    def test_vdf_custom_library_parsed(self, tmp_path, monkeypatch):
        steam = tmp_path / "Steam"
        lib = tmp_path / "ExtraLibrary"
        (steam / "steamapps").mkdir(parents=True)
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            _vdf_with_path(str(lib).replace("\\", "\\\\")), encoding="utf-8"
        )
        monkeypatch.setattr("sampoptim.paths._steam_roots", lambda: [steam])
        libs = steam_library_paths()
        assert steam in libs
        assert lib in libs

    def test_vdf_backslash_unescape(self, tmp_path, monkeypatch):
        steam = tmp_path / "Steam"
        (steam / "steamapps").mkdir(parents=True)
        # Формат Windows: двойные обратные слеши → одинарные
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"path"\t\t"C:\\\\Games\\\\SteamLib"', encoding="utf-8"
        )
        monkeypatch.setattr("sampoptim.paths._steam_roots", lambda: [steam])
        assert any(str(p) == "C:\\Games\\SteamLib" for p in steam_library_paths())

    def test_missing_vdf_returns_roots_only(self, tmp_path, monkeypatch):
        steam = tmp_path / "Steam"
        (steam / "steamapps").mkdir(parents=True)
        monkeypatch.setattr("sampoptim.paths._steam_roots", lambda: [steam])
        assert steam_library_paths() == [steam]


class TestFindGameDir:
    def test_finds_game_via_custom_steam_library(self, tmp_path, monkeypatch):
        """Игра в кастомной библиотеке Steam находится; samp.exe не обязателен."""
        steam = tmp_path / "Steam"
        lib = tmp_path / "D_Library"
        (steam / "steamapps").mkdir(parents=True)
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"path"\t\t"' + str(lib).replace("\\", "\\\\") + '"', encoding="utf-8"
        )
        gta = _mk_gta(lib)
        assert not (gta / "samp.exe").exists()  # SA-MP ещё не установлен
        monkeypatch.setattr("sampoptim.paths._steam_roots", lambda: [steam])
        # Прочие кандидаты (реестр, ProgramFiles) в тестовой среде пусты.
        assert find_game_dir() == gta

    def test_returns_none_without_game(self, tmp_path, monkeypatch):
        monkeypatch.setattr("sampoptim.paths._steam_roots", list)
        monkeypatch.setattr("sampoptim.paths.common_gta_paths", list)
        monkeypatch.setattr("sampoptim.paths._registry_install_paths", list)
        assert find_game_dir() is None


class TestDriveCandidates:
    def test_empty_on_posix(self):
        if sys.platform == "win32":
            return
        assert _drive_gta_candidates() == []

    def test_windows_patterns(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        cands = _drive_gta_candidates()
        assert len(cands) == 26 * 6
        assert any(
            str(c) == "D:\\SteamLibrary\\steamapps\\common\\Grand Theft Auto San Andreas"
            for c in cands
        )
        assert any(str(c) == "E:\\Games\\GTA San Andreas" for c in cands)


class TestScanForGame:
    """Глубокий автопоиск: игра может лежать на уровень ниже кандидата."""

    def test_nested_layout(self, tmp_path):
        from sampoptim.paths import scan_for_game
        deep = tmp_path / "GTA San Andreas" / "SAMP"
        deep.mkdir(parents=True)
        (deep / "gta_sa.exe").write_bytes(b"MZ")

        assert scan_for_game(tmp_path, depth=2) == deep
        assert scan_for_game(tmp_path, depth=1) is None
        assert scan_for_game(deep.parent, depth=1) == deep
        assert scan_for_game(deep, depth=0) == deep

    def test_no_game_returns_none(self, tmp_path):
        from sampoptim.paths import scan_for_game
        (tmp_path / "SomeFolder").mkdir()
        assert scan_for_game(tmp_path, depth=3) is None
