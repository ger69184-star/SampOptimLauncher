"""Общие фикстуры."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def fake_game_dir(tmp_path: Path) -> Path:
    """Каталог, выглядящий как GTA SA + SA-MP."""
    game = tmp_path / "GTA San Andreas"
    game.mkdir(parents=True)
    (game / "gta_sa.exe").write_bytes(b"MZ fake gta")
    (game / "samp.exe").write_bytes(b"MZ fake samp")
    return game


@pytest.fixture()
def store(tmp_path: Path):
    """ConfigStore с изолированным файлом настроек."""
    from sampoptim.config import ConfigStore

    return ConfigStore(path=tmp_path / "config.json")
