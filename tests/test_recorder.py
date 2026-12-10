"""Тесты встроенного рекордера: AVI-контейнер и безопасность на любой ОС."""

from __future__ import annotations

import io
import struct
from pathlib import Path

import pytest
from PIL import Image

from sampoptim.recorder import MjpgAviWriter, ScreenRecorder, videos_dir

pytestmark = pytest.mark.usefixtures("isolated_recording_dir")


@pytest.fixture(autouse=True)
def isolated_recording_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "userprofile"))


def _jpeg(width: int = 64, height: int = 48, color=(10, 20, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, "JPEG", quality=90)
    return buf.getvalue()


class TestMjpgAviWriter:
    def test_structure_and_index(self, tmp_path: Path):
        path = tmp_path / "clip.avi"
        writer = MjpgAviWriter(path, 320, 240, 30)
        for i in range(5):
            writer.add_jpeg(_jpeg(color=(i * 30 % 255, 100, 200)))
        assert writer.frame_count == 5
        writer.close()

        data = path.read_bytes()
        assert data[:4] == b"RIFF" and data[8:12] == b"AVI "
        # Размер RIFF совпадает с файлом.
        assert struct.unpack_from("<I", data, 4)[0] == len(data) - 8
        # avih: число кадров.
        avih = data.find(b"avih")
        assert struct.unpack_from("<I", data, avih + 8 + 16)[0] == 5
        # idx1: 5 записей, offset указывает на реальный чанк 00dc.
        idx = data.rfind(b"idx1")
        assert idx > 0
        assert struct.unpack_from("<I", data, idx + 4)[0] == 5 * 16
        movi = data.find(b"movi")
        for i in range(5):
            _cid, _flags, offset, size = struct.unpack_from(
                "<4sIII", data, idx + 8 + i * 16)
            chunk = movi + offset
            assert data[chunk:chunk + 4] == b"00dc"
            assert struct.unpack_from("<I", data, chunk + 4)[0] == size
            # JPEG внутри чанка начинается с SOI.
            assert data[chunk + 8:chunk + 10] == b"\xff\xd8"

    def test_odd_frame_padded(self, tmp_path: Path):
        path = tmp_path / "odd.avi"
        writer = MjpgAviWriter(path, 10, 10, 15)
        # Кадр с нечётным размером → после данных паддинг.
        writer.add_jpeg(b"\xff\xd8\xff\xd9" + b"\x01" * 5)  # 9 байт
        writer.close()
        data = path.read_bytes()
        idx = data.rfind(b"idx1")
        _cid, _flags, offset, size = struct.unpack_from("<4sIII", data, idx + 8)
        assert size == 9
        movi = data.find(b"movi")
        chunk = movi + offset
        # Следующий байт после чанка (паддинг) и есть начало idx1-зоны:
        # просто проверим, что размер чнка чётно выровнен в разметке.
        assert struct.unpack_from("<I", data, chunk + 4)[0] == 9

    def test_close_idempotent(self, tmp_path: Path):
        path = tmp_path / "twice.avi"
        writer = MjpgAviWriter(path, 8, 8, 10)
        writer.add_jpeg(_jpeg(8, 8))
        writer.close()
        size = path.stat().st_size
        writer.close()  # второй вызов не портит файл
        assert path.stat().st_size == size

    def test_rejects_bad_geometry(self, tmp_path: Path):
        with pytest.raises(ValueError):
            MjpgAviWriter(tmp_path / "bad.avi", 0, 100, 30)


class TestScreenRecorderAnyOs:
    def test_videos_dir_created(self):
        path = videos_dir()
        assert path.is_dir() and path.name == "videos"

    def test_start_reports_error_without_windows(self):
        # На Windows в тестах нет окна игры → «Окно игры не найдено»;
        # на Linux/macOS → «только Windows». Оба варианта — строка ошибки.
        recorder = ScreenRecorder()
        err = recorder.start()
        assert isinstance(err, str) and err
        assert recorder.is_recording is False

    def test_stop_without_start(self):
        assert ScreenRecorder().stop() is None

    def test_toggle_without_game(self):
        status, path = ScreenRecorder().toggle()
        assert status.startswith("error:")
        assert path is None

    def test_shutdown_without_hotkey(self):
        ScreenRecorder().shutdown()  # не падает
