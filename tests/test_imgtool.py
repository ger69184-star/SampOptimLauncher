"""Тесты IMG VER2: чтение, замена на месте, пересборка, восстановление."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from sampoptim import imgtool
from sampoptim.imgtool import SECTOR, ImgArchive, ImgError


def build_img(path: Path, files: dict[str, bytes]) -> Path:
    """Собирает минимальный архив VER2 в штатном виде (word2=0)."""
    names = list(files)
    header_size = 8 + 32 * len(names)
    import math
    header_sectors = math.ceil(header_size / SECTOR)
    offsets = []
    cursor = header_sectors
    for name in names:
        offsets.append(cursor)
        cursor += math.ceil(len(files[name]) / SECTOR)
    with open(path, "wb") as out:
        out.write(b"VER2")
        out.write(struct.pack("<I", len(names)))
        for name, off in zip(names, offsets, strict=True):
            sectors = math.ceil(len(files[name]) / SECTOR)
            out.write(struct.pack("<IHH", off, sectors, 0))
            out.write(name.encode("latin-1")[:24].ljust(24, b"\x00"))
        pad = header_sectors * SECTOR - header_size
        out.write(b"\x00" * pad)
        for name in names:
            data = files[name]
            out.write(data)
            rest = len(data) % SECTOR
            if rest:
                out.write(b"\x00" * (SECTOR - rest))
    return path


@pytest.fixture()
def img(tmp_path: Path) -> Path:
    return build_img(tmp_path / "gta3.img", {
        "infernus.dff": b"DFF-ORIGINAL-INFERNU" + b"\x00" * 100,
        "infernus.txd": b"TXD-ORIGINAL-COLORS" + b"\x00" * 50,
        "taxi.dff": b"TAXI-MODEL-DATA-OK",
    })


@pytest.fixture(autouse=True)
def isolated_data(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))


class TestRead:
    def test_parses_entries(self, img: Path):
        archive = ImgArchive(img)
        assert len(archive.entries) == 3
        names = [e.name for e in archive.entries]
        assert names == ["infernus.dff", "infernus.txd", "taxi.dff"]

    def test_read_roundtrip(self, img: Path):
        archive = ImgArchive(img)
        entry = archive.find("INFERNUS.DFF")  # регистронезависимо
        assert entry is not None
        data = archive.read_entry(entry)
        assert data.startswith(b"DFF-ORIGINAL-INFERNU")
        assert len(data) == entry.byte_size  # word2=0 → полные секторы

    def test_rejects_non_img(self, tmp_path: Path):
        bad = tmp_path / "bad.img"
        bad.write_bytes(b"NOTIMG")
        with pytest.raises(ImgError):
            ImgArchive(bad)

    def test_find_missing(self, img: Path):
        assert ImgArchive(img).find("nope.dff") is None

    def test_iter_names_filter(self, img: Path):
        archive = ImgArchive(img)
        found = list(archive.iter_names("taxi"))
        assert [e.name for e in found] == ["taxi.dff"]


class TestReplaceInplace:
    def test_smaller_payload_keeps_layout(self, img: Path):
        archive = ImgArchive(img)
        entry = archive.find("infernus.txd")
        old_offset, old_size = entry.offset, entry.size
        mode = archive.replace("infernus.txd", b"NEW-TXD")
        assert mode == "inplace"
        again = ImgArchive(img)
        assert len(again.entries) == 3
        e2 = again.find("infernus.txd")
        assert (e2.offset, e2.size) == (old_offset, old_size)  # каталог не тронут
        data = again.read_entry(e2)
        assert data.startswith(b"NEW-TXD")
        assert data[len(b"NEW-TXD"):] == b"\x00" * (len(data) - len(b"NEW-TXD"))

    def test_exact_fit(self, img: Path):
        archive = ImgArchive(img)
        entry = archive.find("taxi.dff")
        payload = b"X" * entry.byte_size  # ровно в разворот
        mode = archive.replace("taxi.dff", payload)
        assert mode == "inplace"
        data = ImgArchive(img).read_entry(ImgArchive(img).find("taxi.dff"))
        assert data == payload

    def test_missing_entry_raises(self, img: Path):
        with pytest.raises(ImgError):
            ImgArchive(img).replace("ghost.dff", b"x")

    def test_empty_payload_raises(self, img: Path):
        with pytest.raises(ImgError):
            ImgArchive(img).replace("taxi.dff", b"")


class TestReplaceRebuild:
    def test_larger_payload_rebuilds(self, img: Path):
        archive = ImgArchive(img)
        big = b"BIG-MODEL" * 500  # ~4.5 КБ > 2 КБ старого разворота
        mode = archive.replace("taxi.dff", big)
        assert mode == "rebuild"
        again = ImgArchive(img)
        assert len(again.entries) == 3
        names = [e.name for e in again.entries]
        assert names == ["infernus.dff", "infernus.txd", "taxi.dff"]
        # Все записи читаются, замена на месте.
        assert again.read_entry(again.find("taxi.dff")).startswith(b"BIG-MODEL")
        assert again.read_entry(again.find("infernus.dff")).startswith(
            b"DFF-ORIGINAL-INFERNU")
        # Каталог непрерывен: смещения строго возрастают без разрывов.
        cursor = (8 + 32 * 3 + SECTOR - 1) // SECTOR
        for entry in again.entries:
            assert entry.offset == cursor
            cursor += entry.size
        # Word2 обнулён, размеры в секторах соответствуют данным.
        taxi = again.find("taxi.dff")
        assert taxi.word2 == 0
        assert taxi.size == (len(big) + SECTOR - 1) // SECTOR

    def test_rebuild_keeps_other_content(self, img: Path):
        archive = ImgArchive(img)
        original_txd = archive.read_entry(archive.find("infernus.txd"))
        archive.replace("taxi.dff", b"Z" * 10_000)
        again = ImgArchive(img)
        assert again.read_entry(again.find("infernus.txd")) == original_txd


class TestBackupRestore:
    def test_replace_then_restore(self, img: Path):
        archive = ImgArchive(img)
        original = archive.read_entry(archive.find("infernus.dff"))
        archive.replace("infernus.dff", b"MODDED" * 400)
        assert ImgArchive(img).read_entry(
            ImgArchive(img).find("infernus.dff")).startswith(b"MODDED")

        assert imgtool.installed_replacements()
        ok = imgtool.restore_entry(img, "infernus.dff")
        assert ok is True
        restored = ImgArchive(img).read_entry(ImgArchive(img).find("infernus.dff"))
        assert restored == original
        assert imgtool.installed_replacements() == []

    def test_restore_without_backup(self, img: Path):
        assert imgtool.restore_entry(img, "taxi.dff") is False

    def test_manifest_records_entry(self, img: Path):
        ImgArchive(img).replace("taxi.dff", b"Q" * 5000)
        records = imgtool.installed_replacements()
        assert len(records) == 1
        assert records[0]["entry"] == "taxi.dff"


class TestLooseFiles:
    def test_replace_and_restore(self, tmp_path: Path):
        game = tmp_path / "game"
        (game / "anim").mkdir(parents=True)
        target = game / "anim" / "ped.ifp"
        target.write_bytes(b"ORIGINAL-IFP")
        source = tmp_path / "ped.ifp"
        source.write_bytes(b"MODDED-IFP")

        imgtool.replace_loose_file(game, "anim/ped.ifp", source)
        assert target.read_bytes() == b"MODDED-IFP"
        records = imgtool.installed_loose_replacements()
        assert records[0]["target"] == "anim/ped.ifp"

        assert imgtool.restore_loose_file("anim/ped.ifp") is True
        assert target.read_bytes() == b"ORIGINAL-IFP"
        assert imgtool.installed_loose_replacements() == []

    def test_target_must_exist(self, tmp_path: Path):
        game = tmp_path / "game"
        game.mkdir()
        source = tmp_path / "x.dat"
        source.write_bytes(b"x")
        with pytest.raises(ImgError):
            imgtool.replace_loose_file(game, "data/missing.dat", source)

    def test_path_traversal_blocked(self, tmp_path: Path):
        game = tmp_path / "game"
        game.mkdir()
        source = tmp_path / "x.dat"
        source.write_bytes(b"x")
        with pytest.raises(ImgError):
            imgtool.replace_loose_file(game, "../evil.dat", source)

    def test_suggest_target(self, tmp_path: Path):
        game = tmp_path / "game"
        (game / "anim").mkdir(parents=True)
        (game / "anim" / "ped.ifp").write_bytes(b"x")
        assert imgtool.suggest_loose_target(game, "ped.ifp") == "anim/ped.ifp"
        assert imgtool.suggest_loose_target(game, "nope.ifp") is None


class TestHelpers:
    def test_find_img_files(self, tmp_path: Path):
        game = tmp_path / "game"
        (game / "models").mkdir(parents=True)
        (game / "models" / "gta3.img").write_bytes(b"VER2")
        (game / "models" / "player.img").write_bytes(b"VER2")
        (game / "root.img").write_bytes(b"VER2")
        found = imgtool.find_img_files(game)
        names = [p.name for p in found]
        assert names == ["gta3.img", "player.img", "root.img"]

    def test_list_entries_limit(self, img: Path):
        entries, total = imgtool.list_entries(img, "", limit=2)
        assert total == 3
        assert len(entries) == 2


class TestPartialWord2:
    """Записи с word2>0 (точная длина не кратна сектору)."""

    def _make_partial_img(self, tmp_path: Path) -> tuple[Path, bytes]:
        img = tmp_path / "part.img"
        payload = (b"PARTIAL-MODEL-DATA" * 200)[:3000]  # 3000 Б: word1=2, word2=3000
        header = b"VER2" + struct.pack("<I", 1)
        # Данные начинаются со сектора 1 — после каталога (как в играх).
        entry = struct.pack("<IHH", 1, 2, 3000) + b"part.dff".ljust(24, b"\x00")
        blob = (header + entry).ljust(2048, b"\x00") + payload.ljust(4096, b"\x00")
        img.write_bytes(blob)
        return img, payload

    def test_read_trims_to_word2(self, tmp_path: Path) -> None:
        img, payload = self._make_partial_img(tmp_path)
        entry = ImgArchive(img).find("part.dff")
        assert ImgArchive(img).read_entry(entry) == payload

    def test_replace_and_restore_roundtrip(self, tmp_path: Path) -> None:
        img, payload = self._make_partial_img(tmp_path)
        original = ImgArchive(img).read_entry(ImgArchive(img).find("part.dff"))
        assert len(original) == 3000

        mode = ImgArchive(img).replace("part.dff", b"MOD")
        assert mode == "inplace"
        modded = ImgArchive(img).read_entry(ImgArchive(img).find("part.dff"))
        assert modded.startswith(b"MOD")

        assert imgtool.restore_entry(img, "part.dff") is True
        restored = ImgArchive(img).read_entry(ImgArchive(img).find("part.dff"))
        assert restored == original
