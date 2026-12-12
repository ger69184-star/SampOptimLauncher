"""Скачивание файлов с прогрессом и безопасная распаковка архивов.

Без сторонних зависимостей: urllib + zipfile. Каждая операция сообщает
прогресс через callback (вызывается из рабочего потока).
"""

from __future__ import annotations

import shutil
import threading
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from . import __version__

USER_AGENT = f"SampOptimLauncher/{__version__}"

ProgressCallback = Callable[[int, int], None]   # (bytes_done, bytes_total)
MessageCallback = Callable[[str], None]


class DownloadError(Exception):
    pass


@dataclass
class DownloadResult:
    path: Path
    bytes_written: int
    cancelled: bool = False


def download_file(
    url: str,
    dest: Path,
    progress: ProgressCallback | None = None,
    message: MessageCallback | None = None,
    timeout: float = 30.0,
    chunk_size: int = 64 * 1024,
    cancel_event: threading.Event | None = None,
) -> DownloadResult:
    """Скачивает url в dest. Промежуточный файл — dest.with_suffix('.part')."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except OSError as exc:
        raise DownloadError(f"Не удалось скачать {url}: {exc}") from exc

    total = 0
    try:
        header_len = response.headers.get("Content-Length")
        total = int(header_len) if header_len and header_len.isdigit() else 0
    except (AttributeError, ValueError):
        total = 0

    written = 0
    cancelled = False
    try:
        with open(part, "wb") as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    # Файл пока открыт: на Windows нельзя удалять его в этом
                    # блоке (WinError 32) — выходим и удаляем после закрытия.
                    cancelled = True
                    break
                try:
                    chunk = response.read(chunk_size)
                except OSError as exc:
                    raise DownloadError(f"Ошибка чтения потока: {exc}") from exc
                if not chunk:
                    break
                handle.write(chunk)
                written += len(chunk)
                if progress:
                    progress(written, total)
        if cancelled:
            part.unlink(missing_ok=True)
            if message:
                message("Загрузка отменена")
            return DownloadResult(path=dest, bytes_written=0, cancelled=True)
    except BaseException:
        # Сбой посередине: обрывок НЕ превращаем в «успешный» файл.
        part.unlink(missing_ok=True)
        raise
    finally:
        response.close()

    if written == 0:
        part.unlink(missing_ok=True)
        raise DownloadError(f"Пустой ответ от {url}")
    if total and written < total:
        # Соединение закрыли раньше времени — файл был бы битым.
        part.unlink(missing_ok=True)
        raise DownloadError(
            f"Скачивание прервано: {written} из {total} байт ({url})")
    try:
        part.replace(dest)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise DownloadError(f"Не удалось сохранить файл: {exc}") from exc
    return DownloadResult(path=dest, bytes_written=written)


# ---------------------------------------------------------------------------
# Архивы
# ---------------------------------------------------------------------------

def _is_unsafe_member(name: str) -> bool:
    """Zip-slip / абсолютные пути / пустые имена."""
    if not name or name.startswith(("/", "\\")):
        return True
    posix = PurePosixPath(name)
    win = PureWindowsPath(name)
    if posix.is_absolute() or win.is_absolute():
        return True
    if ".." in posix.parts or ".." in win.parts:
        return True
    if ":" in name.split("/")[0] and not name.startswith("./"):  # C:\...
        return True
    return False


def extract_zip(
    archive: Path,
    dest_dir: Path,
    strip_top_dir: bool = True,
    only: Callable[[str], bool] | None = None,
    message: MessageCallback | None = None,
) -> list[Path]:
    """Распаковка zip в dest_dir.

    strip_top_dir — убрать единую верхнюю папку (типично для zip с GitHub:
    ``repo-branch/...``). only — фильтр путей (относительный путь после
    strip). Возвращает список записанных файлов.
    """
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    with zipfile.ZipFile(archive) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        top_dirs: set[str] = set()
        for name in names:
            parts = PurePosixPath(name).parts
            if len(parts) > 1:
                top_dirs.add(parts[0])
            else:
                top_dirs.add("")  # файл в корне — не стрипаем
        do_strip = strip_top_dir and len(top_dirs) == 1 and "" not in top_dirs

        for name in names:
            if _is_unsafe_member(name):
                if message:
                    message(f"Пропуск небезопасного файла: {name}")
                continue
            rel = PurePosixPath(name)
            if do_strip:
                rel = PurePosixPath(*rel.parts[1:])
            rel_str = rel.as_posix()
            if not rel_str or rel_str == ".":
                continue
            if only is not None and not only(rel_str):
                continue
            target = dest_dir / rel_str
            # Финальная проверка, что путь внутри dest_dir.
            try:
                target.resolve().relative_to(dest_dir.resolve())
            except ValueError:
                if message:
                    message(f"Пропуск файла вне каталога: {name}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            written.append(target)
    return written


def download_zip(
    url: str,
    dest_dir: Path,
    strip_top_dir: bool = True,
    only: Callable[[str], bool] | None = None,
    progress: ProgressCallback | None = None,
    message: MessageCallback | None = None,
    cancel_event: threading.Event | None = None,
    keep_archive: bool = False,
) -> list[Path]:
    """Скачивает архив во временный файл и распаковывает."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = dest_dir / "_download.zip"
    try:
        result = download_file(
            url, archive, progress=progress, message=message,
            cancel_event=cancel_event,
        )
        if result.cancelled:
            return []
        return extract_zip(
            archive, dest_dir, strip_top_dir=strip_top_dir, only=only,
            message=message,
        )
    finally:
        if not keep_archive:
            archive.unlink(missing_ok=True)
