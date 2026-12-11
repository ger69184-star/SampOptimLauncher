"""Тесты применения оптимизации (конфиг для игры + samp.cfg)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from sampoptim import optimizer as optimizer_mod
from sampoptim.config import OptimizeSettings
from sampoptim.optimizer import (
    apply_all,
    apply_fps_limit,
    config_snapshot,
    find_samp_cfg,
    user_files_candidates,
    write_optimizer_config,
)
from sampoptim.paths import optimizer_config_path, optimizer_script_path


def make_user_files(tmp: Path, with_cfg: bool = True) -> Path:
    """Создаёт Documents/GTA San Andreas User Files/SAMP/samp.cfg."""
    docs = tmp / "Documents"
    user_files = docs / "GTA San Andreas User Files"
    (user_files / "SAMP").mkdir(parents=True, exist_ok=True)
    if with_cfg:
        (user_files / "SAMP" / "samp.cfg").write_text(
            "name=Player\nfpslimit=0\nlagcomp=1\n", encoding="utf-8")
    return user_files


class TestWriteConfig:
    def test_writes_json(self, fake_game_dir: Path):
        opt = OptimizeSettings(far_clip=0.5, particles=False, color_filter="warm")
        path = write_optimizer_config(fake_game_dir, opt)
        assert path == optimizer_config_path(fake_game_dir)
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["far_clip"] == 0.5
        assert data["particles"] is False
        assert data["color_filter"] == "warm"
        assert data["version"] == 1

    def test_values_clamped_on_write(self, fake_game_dir: Path):
        opt = OptimizeSettings(far_clip=99.0, clouds=-3.0)
        path = write_optimizer_config(fake_game_dir, opt)
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["far_clip"] == 2.0
        assert data["clouds"] == 0.0

    def test_config_snapshot(self, fake_game_dir: Path):
        write_optimizer_config(fake_game_dir, OptimizeSettings())
        snap = config_snapshot(fake_game_dir)
        assert snap is not None and "far_clip" in snap

    def test_snapshot_missing(self, fake_game_dir: Path):
        assert config_snapshot(fake_game_dir) is None


class TestFpsLimit:
    def test_updates_existing_key(self, tmp_path: Path, monkeypatch):
        user_files = make_user_files(tmp_path)
        monkeypatch.setattr("sampoptim.optimizer.user_files_candidates",
                            lambda game_dir: [user_files])
        cfg = apply_fps_limit(tmp_path, 60)
        assert cfg is not None
        assert "fpslimit=60" in cfg.read_text(encoding="utf-8")
        # Остальные строки сохранены.
        text = cfg.read_text(encoding="utf-8")
        assert "name=Player" in text
        assert "lagcomp=1" in text

    def test_appends_missing_key(self, tmp_path: Path, monkeypatch):
        user_files = make_user_files(tmp_path)
        cfg_path = user_files / "SAMP" / "samp.cfg"
        cfg_path.write_text("name=Player\n", encoding="utf-8")
        monkeypatch.setattr("sampoptim.optimizer.user_files_candidates",
                            lambda game_dir: [user_files])
        cfg = apply_fps_limit(tmp_path, 100)
        assert cfg is not None
        assert cfg.read_text(encoding="utf-8").strip().endswith("fpslimit=100")

    def test_no_cfg_file(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr("sampoptim.optimizer.user_files_candidates",
                            lambda game_dir: [])
        assert apply_fps_limit(tmp_path, 60) is None
        assert find_samp_cfg(tmp_path) is None

    def test_unlimited(self, tmp_path: Path, monkeypatch):
        user_files = make_user_files(tmp_path)
        monkeypatch.setattr("sampoptim.optimizer.user_files_candidates",
                            lambda game_dir: [user_files])
        cfg = apply_fps_limit(tmp_path, 0)
        assert cfg is not None
        assert "fpslimit=0" in cfg.read_text(encoding="utf-8")

    def test_candidates_include_docs(self, tmp_path: Path):
        candidates = user_files_candidates(tmp_path)
        assert any("GTA San Andreas User Files" in str(c) for c in candidates)


class TestApplyAll:
    def test_report(self, fake_game_dir: Path, tmp_path: Path, monkeypatch):
        user_files = make_user_files(tmp_path)
        monkeypatch.setattr("sampoptim.optimizer.user_files_candidates",
                            lambda game_dir: [user_files])
        report = apply_all(fake_game_dir, OptimizeSettings())
        assert report["config"] is not None
        assert report["fps_cfg"] is not None
        # Скрипт ещё не установлен.
        assert report["script"] is None
        assert not optimizer_script_path(fake_game_dir).exists()

    def test_report_with_script(self, fake_game_dir: Path, tmp_path: Path, monkeypatch):
        user_files = make_user_files(tmp_path)
        monkeypatch.setattr("sampoptim.optimizer.user_files_candidates",
                            lambda game_dir: [user_dir for user_dir in [user_files]])
        script = optimizer_script_path(fake_game_dir)
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("-- test", encoding="utf-8")
        report = apply_all(fake_game_dir, OptimizeSettings())
        assert report["script"] == str(script)


class TestKnownDocuments:
    """Регресс: Documents из Known Folders (OneDrive) ищется первым."""

    def test_candidates_prepend_known_documents(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            optimizer_mod, "_known_documents_dir", lambda: "D:/OneDrive/Documents")
        game_dir = tmp_path / "GTA San Andreas"
        game_dir.mkdir()
        candidates = optimizer_mod.user_files_candidates(game_dir)
        assert candidates[0] == Path(
            "D:/OneDrive/Documents/GTA San Andreas User Files")

    @pytest.mark.skipif(sys.platform == "win32",
                        reason="Known Folders работают только на Windows")
    def test_known_documents_none_on_posix(self):
        # на POSIX Known Folders недоступны → фолбэк работает;
        # на Windows здесь реальный путь (см. skipif)
        assert optimizer_mod._known_documents_dir() is None
