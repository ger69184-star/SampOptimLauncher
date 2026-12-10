"""Тесты скачивания и распаковки (локальный HTTP-сервер + zip-фикстуры)."""

from __future__ import annotations

import threading
import time
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sampoptim.downloader import (
    DownloadError,
    download_file,
    download_zip,
    extract_zip,
)


@pytest.fixture()
def http_root(tmp_path: Path) -> Path:
    return tmp_path / "www"


@pytest.fixture()
def http_server(http_root: Path):
    http_root.mkdir(parents=True, exist_ok=True)

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(http_root), **kwargs)

        def log_message(self, *args):  # noqa: D102 — тихий сервер
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def make_zip(path: Path, files: dict[str, bytes], top_dir: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            full = f"{top_dir}/{name}" if top_dir else name
            zf.writestr(full, content)
    return path


class TestDownloadFile:
    def test_simple_download(self, http_server: str, tmp_path: Path):
        (tmp_path / "www" / "a.txt").write_bytes(b"hello world")
        dest = tmp_path / "out" / "a.txt"
        progress: list[tuple[int, int]] = []
        result = download_file(f"{http_server}/a.txt", dest,
                               progress=lambda d, t: progress.append((d, t)))
        assert dest.read_bytes() == b"hello world"
        assert result.bytes_written == 11
        assert progress and progress[-1][0] == 11

    def test_404_raises(self, http_server: str, tmp_path: Path):
        with pytest.raises(DownloadError):
            download_file(f"{http_server}/missing.bin", tmp_path / "x.bin")

    def test_cancel(self, http_server: str, tmp_path: Path):
        big = bytes(range(256)) * 400  # ~100 КБ
        (tmp_path / "www" / "big.bin").write_bytes(big)
        event = threading.Event()
        event.set()  # отменяем сразу
        dest = tmp_path / "big_out.bin"
        result = download_file(f"{http_server}/big.bin", dest, cancel_event=event)
        assert result.cancelled is True
        assert not dest.exists()

    def test_no_part_left_on_success(self, http_server: str, tmp_path: Path):
        (tmp_path / "www" / "a.txt").write_bytes(b"data")
        dest = tmp_path / "a.txt"
        download_file(f"{http_server}/a.txt", dest)
        assert not (tmp_path / "a.txt.part").exists()


class TestExtractZip:
    def test_strip_top_dir(self, tmp_path: Path):
        archive = make_zip(tmp_path / "a.zip", {"inner.txt": b"x"},
                           top_dir="repo-main")
        out = tmp_path / "out"
        files = extract_zip(archive, out, strip_top_dir=True)
        assert (out / "inner.txt").read_bytes() == b"x"
        assert len(files) == 1

    def test_no_strip_when_multiple_tops(self, tmp_path: Path):
        with zipfile.ZipFile(tmp_path / "a.zip", "w") as zf:
            zf.writestr("dir1/a.txt", b"a")
            zf.writestr("dir2/b.txt", b"b")
        out = tmp_path / "out"
        extract_zip(tmp_path / "a.zip", out, strip_top_dir=True)
        assert (out / "dir1" / "a.txt").exists()
        assert (out / "dir2" / "b.txt").exists()

    def test_zip_slip_blocked(self, tmp_path: Path):
        with zipfile.ZipFile(tmp_path / "evil.zip", "w") as zf:
            zf.writestr("../escape.txt", b"pwn")
            zf.writestr("/abs.txt", b"pwn")
            zf.writestr("ok.txt", b"fine")
        out = tmp_path / "out"
        files = extract_zip(tmp_path / "evil.zip", out)
        assert not (tmp_path / "escape.txt").exists()
        assert not (out / "abs.txt").exists()
        assert (out / "ok.txt").read_bytes() == b"fine"
        assert len(files) == 1

    def test_only_filter(self, tmp_path: Path):
        archive = make_zip(tmp_path / "a.zip",
                           {"keep.lua": b"--k", "skip.log": b"--s"})
        out = tmp_path / "out"
        files = extract_zip(archive, out, only=lambda p: p.endswith(".lua"))
        assert [f.name for f in files] == ["keep.lua"]
        assert not (out / "skip.log").exists()


class TestDownloadZip:
    def test_end_to_end(self, http_server: str, tmp_path: Path):
        make_zip(tmp_path / "www" / "mod.zip",
                 {"mod/main.lua": b"-- main", "mod/readme.txt": b"r"},
                 top_dir="mod-1.0")
        # make_zip положил архив в www; скачиваем его как обычный файл.
        out = tmp_path / "installed"
        files = download_zip(f"{http_server}/mod.zip", out, strip_top_dir=True)
        assert (out / "mod" / "main.lua").read_bytes() == b"-- main"
        assert not (out / "_download.zip").exists()
        assert len(files) == 2

    def test_cancel_returns_empty(self, http_server: str, tmp_path: Path):
        make_zip(tmp_path / "www" / "m.zip", {"a.lua": b"x"})
        event = threading.Event()
        event.set()
        files = download_zip(f"{http_server}/m.zip", tmp_path / "out",
                             cancel_event=event)
        assert files == []


class TestPartialDownload:
    """Обрыв посередине не должен оставлять «успешный» файл-обрывок."""

    def test_truncated_body_raises_and_leaves_no_dest(self, tmp_path: Path):
        """Сервер обещает 1000 байт и закрывает соединение после 10."""
        import socket
        import threading as th

        def server(sock_ready) -> None:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            port = srv.getsockname()[1]
            sock_ready.append(port)
            conn, _ = srv.accept()
            try:
                conn.recv(4096)
                conn.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n"
                    b"Content-Type: application/zip\r\n\r\n" + b"x" * 10
                )
                # Закрываем до отдачи всех 1000 байт.
            finally:
                conn.close()
                srv.close()

        ports: list[int] = []
        thread = th.Thread(target=server, args=(ports,), daemon=True)
        thread.start()
        deadline = time.time() + 5
        while not ports and time.time() < deadline:
            time.sleep(0.01)
        assert ports, "сервер не поднялся"

        dest = tmp_path / "truncated.bin"
        with pytest.raises(DownloadError):
            download_file(f"http://127.0.0.1:{ports[0]}/x.zip", dest)
        assert not dest.exists(), "обрывок не должен стать файлом"
        assert not (tmp_path / "truncated.bin.part").exists()
