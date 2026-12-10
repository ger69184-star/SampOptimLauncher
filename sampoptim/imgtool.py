"""Работа с архивами IMG GTA SA (версия VER2) — замена моделей/текстур.

Формат (GTA SA, VER2):
  header:  b"VER2" + uint32 count
  entry:   uint32 offset_секторов, uint16 секторов_данных, uint16 word2, char[24] имя
  данные:  выровнены по 2048 байт, смещения абсолютные от начала файла.

Стратегия замены:
  * новый файл влезает в старый разворот (секторы) — перезапись на месте
    с нулевой подгонкой, каталог не трогается (разрывов между файлами нет);
  * не влезает — полная пересборка архива в соседний файл + атомарная
    замена (каталог пересобирается, порядок входов сохраняется).

Оригинальные данные сохраняются в data/img_backups, все замены
фиксируются в манифесте data/img_replacements.json — по нему работает
восстановление.
"""

from __future__ import annotations

import json
import math
import os
import struct
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import data_dir

SECTOR = 2048
MAGIC = b"VER2"
ENTRY_SIZE = 32
MAX_NAME = 24

ProgressCallback = Callable[[int, int], None]   # (сделано, всего) — «всего» может быть 0
MessageCallback = Callable[[str], None]


class ImgError(Exception):
    pass


def _size_words(byte_len: int) -> tuple[int, int]:
    """(word1=секторы, word2) для точной длины byte_len.

    word2 = 0 для кратных сектору, иначе точное число байт (так же
    трактуется при чтении в ``ImgEntry``/``read_entry``); для длин
    ≥ 64 КБ упаковать в WORD нельзя — оставляем 0 (последний сектор
    читается с нулевым хвостом, загрузчикам мешает только мусор).
    """
    sectors = (byte_len + SECTOR - 1) // SECTOR
    if byte_len % SECTOR == 0 or byte_len >= 0x10000:
        return sectors, 0
    return sectors, byte_len


def _write_size_words(handle: Any, entry_index: int, byte_len: int) -> None:
    """Перезаписывает word1/word2 каталога.

    Раскладка: magic(4) + count(4) + записи по 32 байта; внутри записи
    offset(4), word1(2), word2(2), name(24) → позиция word1 = 8 + i*32 + 4.
    """
    word1, word2 = _size_words(byte_len)
    handle.seek(8 + entry_index * ENTRY_SIZE + 4)
    handle.write(struct.pack("<HH", word1, word2))


def _pad_sectors(data: bytes) -> bytes:
    rest = len(data) % SECTOR
    if rest:
        data += b"\x00" * (SECTOR - rest)
    return data


def _ceil_sectors(size: int) -> int:
    return math.ceil(size / SECTOR) if size else 0


@dataclass
class ImgEntry:
    """Одна запись каталога архива."""

    name: str
    offset: int      # в секторах
    size: int        # в секторах (данные)
    word2: int       # второй WORD штатных файлов = 0
    index: int = 0   # позиция в каталоге (для точечных правок)

    @property
    def byte_size(self) -> int:
        return self.size * SECTOR


def _decode_name(raw: bytes) -> str:
    stop = raw.find(b"\x00")
    if stop != -1:
        raw = raw[:stop]
    return raw.decode("latin-1", errors="replace")


class ImgArchive:
    """Открытый архив VER2 (только чтение структуры; запись — replace())."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        if not self.path.is_file():
            raise ImgError(f"Архив не найден: {self.path}")
        self.entries: list[ImgEntry] = []
        self._read_dir()

    def _read_dir(self) -> None:
        with open(self.path, "rb") as handle:
            magic = handle.read(4)
            if magic != MAGIC:
                raise ImgError(f"{self.path.name}: не архив IMG VER2 "
                               f"(сигнатура {magic!r})")
            raw_count = handle.read(4)
            if len(raw_count) != 4:
                raise ImgError(f"{self.path.name}: обрезанный заголовок")
            count = struct.unpack("<I", raw_count)[0]
            if count > 200_000:
                raise ImgError(f"{self.path.name}: подозрительное число записей: {count}")
            table = handle.read(count * ENTRY_SIZE)
            if len(table) < count * ENTRY_SIZE:
                raise ImgError(f"{self.path.name}: обрезанный каталог")
            for i in range(count):
                chunk = table[i * ENTRY_SIZE:(i + 1) * ENTRY_SIZE]
                offset, size, word2 = struct.unpack_from("<IHH", chunk, 0)
                name = _decode_name(chunk[8:32])
                self.entries.append(ImgEntry(name=name, offset=offset,
                                             size=size, word2=word2, index=i))

    # -- чтение ------------------------------------------------------------

    def find(self, name: str) -> ImgEntry | None:
        """Поиск записи (регистронезависимо)."""
        needle = name.lower()
        for entry in self.entries:
            if entry.name.lower() == needle:
                return entry
        return None

    def read_entry(self, entry: ImgEntry) -> bytes:
        """Сырые данные записи (с выравниванием; word2>0 — обрезка по нему)."""
        with open(self.path, "rb") as handle:
            handle.seek(entry.offset * SECTOR)
            raw = handle.read(entry.byte_size)
        if entry.word2 and entry.word2 < len(raw):
            # Нестандартный файл (например, после сборки другими инструментами):
            # word2 трактуется как размер в байтах (согласно unpack-реализациям).
            raw = raw[:entry.word2]
        return raw

    def iter_names(self, needle: str = "", limit: int | None = None) -> Iterator[ImgEntry]:
        """Записи, содержащие needle в имени (без учёта регистра)."""
        q = (needle or "").strip().lower()
        shown = 0
        for entry in self.entries:
            if q and q not in entry.name.lower():
                continue
            yield entry
            shown += 1
            if limit is not None and shown >= limit:
                return

    # -- запись ------------------------------------------------------------

    def replace(self, entry_name: str, new_data: bytes,
                progress: ProgressCallback | None = None,
                message: MessageCallback | None = None) -> str:
        """Заменяет данные записи. Возвращает режим: 'inplace' | 'rebuild'.

        Перед заменой оригинальные данные сохраняются в бэкап (если бэкапа
        для этой записи ещё нет).
        """
        entry = self.find(entry_name)
        if entry is None:
            raise ImgError(f"Запись не найдена в {self.path.name}: {entry_name}")
        if not new_data:
            raise ImgError("Пустой файл замены")
        if "\x00" in entry.name or len(entry.name.encode("latin-1", errors="replace")) > MAX_NAME:
            raise ImgError(f"Недопустимое имя записи: {entry.name!r}")

        backup = _backup_entry(self.path, entry, self.read_entry(entry))
        _note_replacement(self.path, entry.name, backup)

        new_sectors = _ceil_sectors(len(new_data))
        if new_sectors <= entry.size:
            if message:
                message(f"Замена на месте: {entry.name} "
                        f"({len(new_data)} Б ≤ {entry.byte_size} Б)")
            self._write_inplace(entry, new_data, progress)
            return "inplace"
        if message:
            message(f"Пересборка архива: {entry.name} больше старого разворота "
                    f"({len(new_data)} Б > {entry.byte_size} Б)")
        self._rebuild(entry.name, new_data, progress, message)
        return "rebuild"

    def _write_inplace(self, entry: ImgEntry, data: bytes,
                       progress: ProgressCallback | None) -> None:
        payload = _pad_sectors(data)
        with open(self.path, "r+b") as handle:
            handle.seek(entry.offset * SECTOR)
            handle.write(payload)
            # Каталог обязан согласовываться с новым размером, иначе чтение
            # (и особенно восстановление из бэкапа) вернёт старую длину.
            _write_size_words(handle, entry.index, len(data))
            handle.flush()
            os.fsync(handle.fileno())
        if progress:
            progress(1, 1)

    def _rebuild(self, replace_name: str, new_data: bytes,
                 progress: ProgressCallback | None,
                 message: MessageCallback | None) -> None:
        """Полная пересборка: каталог + данные без разрывов, атомарная замена."""
        tmp = self.path.with_suffix(self.path.suffix + ".new")
        total = len(self.entries)
        try:
            with open(self.path, "rb") as src, open(tmp, "wb") as out:
                # Шапка.
                out.write(MAGIC)
                out.write(struct.pack("<I", total))
                # Считаем новые смещения заранее.
                header_size = ENTRY_SIZE * total + 8
                header_sectors = _ceil_sectors(header_size)
                offsets: list[int] = []
                sizes: list[int] = []
                cursor = header_sectors
                replaced_sectors = _ceil_sectors(len(new_data))
                for entry in self.entries:
                    offsets.append(cursor)
                    if entry.name.lower() == replace_name.lower():
                        sizes.append(replaced_sectors)
                        cursor += replaced_sectors
                    else:
                        sizes.append(entry.size)
                        cursor += entry.size
                # Каталог.
                for entry, off, size in zip(self.entries, offsets, sizes, strict=True):
                    name_raw = entry.name.encode("latin-1", errors="replace")[:MAX_NAME]
                    name_raw = name_raw.ljust(MAX_NAME, b"\x00")
                    word2 = 0  # как в штатных файлах игры
                    out.write(struct.pack("<IHH", off, size, word2))
                    out.write(name_raw)
                # Паддинг шапки до сектора.
                written = 8 + ENTRY_SIZE * total
                pad = header_sectors * SECTOR - written
                if pad:
                    out.write(b"\x00" * pad)
                # Данные в порядке каталога.
                for index, (entry, _off, _size) in enumerate(
                        zip(self.entries, offsets, sizes, strict=True)):
                    if entry.name.lower() == replace_name.lower():
                        payload = _pad_sectors(new_data)
                        out.write(payload)
                    else:
                        src.seek(entry.offset * SECTOR)
                        remaining = entry.size * SECTOR
                        while remaining > 0:
                            chunk = src.read(min(1 << 20, remaining))
                            if not chunk:
                                raise ImgError(
                                    f"{self.path.name}: неожиданный конец файла "
                                    f"при чтении {entry.name}")
                            out.write(chunk)
                            remaining -= len(chunk)
                    if progress:
                        progress(index + 1, total)
                    if message and (index + 1) % 4000 == 0:
                        message(f"Пересборка: {index + 1}/{total}…")
            os.replace(tmp, self.path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        # Каталог изменился — перечитываем.
        self._read_dir()


# ---------------------------------------------------------------------------
# Бэкапы и манифест замен
# ---------------------------------------------------------------------------

def _backup_root() -> Path:
    root = data_dir() / "img_backups"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _manifest_path() -> Path:
    return data_dir() / "img_replacements.json"


def _load_manifest() -> dict:
    try:
        data = json.loads(_manifest_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_manifest(manifest: dict) -> None:
    path = _manifest_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(path)


def _img_key(img_path: Path) -> str:
    return Path(img_path).name.lower()


def _flat(name: str) -> str:
    return name.replace("/", "__").replace("\\", "__")


def _backup_entry(img_path: Path, entry: ImgEntry, data: bytes) -> Path:
    """Сохраняет оригинальные данные записи (только при первой замене)."""
    key = _img_key(img_path)
    slot = _backup_root() / key
    slot.mkdir(parents=True, exist_ok=True)
    backup = slot / f"{_flat(entry.name)}.bin"
    if not backup.exists():
        backup.write_bytes(data)
    return backup


def _note_replacement(img_path: Path, entry_name: str, backup: Path) -> None:
    manifest = _load_manifest()
    key = _img_key(img_path)
    entries = manifest.setdefault(key, {})
    entries[entry_name.lower()] = {
        "img": str(img_path),
        "entry": entry_name,
        "backup": str(backup.relative_to(data_dir())) if backup.is_relative_to(data_dir()) else str(backup),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    _save_manifest(manifest)


# ---------------------------------------------------------------------------
# Публичное API для UI
# ---------------------------------------------------------------------------

def find_img_files(game_dir: Path) -> list[Path]:
    """Доступные архивы IMG в каталоге игры (models/*.img и корень)."""
    out: list[Path] = []
    for base in (Path(game_dir) / "models", Path(game_dir)):
        if not base.is_dir():
            continue
        for cand in sorted(base.glob("*.img")):
            if cand.is_file() and cand not in out:
                out.append(cand)
    return out


def list_entries(img_path: Path, needle: str = "",
                 limit: int = 300) -> tuple[list[ImgEntry], int]:
    """(первые limit записей под фильтр, всего подходящих)."""
    archive = ImgArchive(img_path)
    total = sum(1 for _ in archive.iter_names(needle))
    entries = list(archive.iter_names(needle, limit=limit))
    return entries, total


def extract_entry(img_path: Path, entry_name: str, dest: Path) -> Path:
    archive = ImgArchive(img_path)
    entry = archive.find(entry_name)
    if entry is None:
        raise ImgError(f"Запись не найдена: {entry_name}")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(archive.read_entry(entry))
    return dest


def replace_entry(game_dir: Path, img_path: Path, entry_name: str,
                  source_file: Path,
                  progress: ProgressCallback | None = None,
                  message: MessageCallback | None = None) -> str:
    """Заменяет запись в архиве данными из source_file. Возвращает режим."""
    from .game import is_game_running
    if is_game_running():
        raise ImgError("Закройте игру перед заменой файлов")
    source = Path(source_file)
    if not source.is_file():
        raise ImgError(f"Файл замены не найден: {source}")
    data = source.read_bytes()
    archive = ImgArchive(img_path)
    return archive.replace(entry_name, data, progress=progress, message=message)


def restore_entry(img_path: Path, entry_name: str,
                  progress: ProgressCallback | None = None,
                  message: MessageCallback | None = None) -> bool:
    """Возвращает оригинальные данные записи из бэкапа."""
    manifest = _load_manifest()
    key = _img_key(img_path)
    record = (manifest.get(key) or {}).get(entry_name.lower())
    if not record:
        return False
    backup = Path(record["backup"])
    if not backup.is_absolute():
        backup = data_dir() / backup
    if not backup.is_file():
        raise ImgError(f"Бэкап не найден: {backup}")
    archive = ImgArchive(img_path)
    payload = backup.read_bytes()
    archive.replace(entry_name, payload, progress=progress, message=message)
    # После пересборки каталог мог остаться с округлением вверх —
    # фиксируем точную длину оригинала.
    archive = ImgArchive(img_path)
    entry = archive.find(entry_name)
    if entry is not None:
        with open(img_path, "r+b") as handle:
            _write_size_words(handle, entry.index, len(payload))
            handle.flush()
            os.fsync(handle.fileno())
    # Бэкап израсходован — убираем и его, и запись манифеста.
    try:
        backup.unlink()
    except OSError:
        pass
    manifest[key].pop(entry_name.lower(), None)
    if not manifest[key]:
        manifest.pop(key, None)
    _save_manifest(manifest)
    if message:
        message(f"Оригинал восстановлен: {entry_name}")
    return True


def installed_replacements() -> list[dict]:
    """Список всех замен из манифеста (для UI)."""
    out: list[dict] = []
    for _key, entries in _load_manifest().items():
        for record in entries.values():
            out.append({
                "img": record.get("img", ""),
                "entry": record.get("entry", ""),
                "at": record.get("at", ""),
            })
    out.sort(key=lambda r: (r["img"], r["entry"]))
    return out


# ---------------------------------------------------------------------------
# Прямая замена «обычных» файлов игры (anim/ped.ifp, data/*, sfx/*…)
# ---------------------------------------------------------------------------

def _loose_manifest_path() -> Path:
    return data_dir() / "file_replacements.json"


def _load_loose_manifest() -> dict:
    try:
        data = json.loads(_loose_manifest_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_loose_manifest(manifest: dict) -> None:
    path = _loose_manifest_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(path)


def suggest_loose_target(game_dir: Path, source_name: str) -> str | None:
    """Ищет существующий файл с таким именем в типовых папках игры."""
    name = source_name.lower()
    roots = ["anim", "data", "models", "sfx", "cleo", "scripts", "moonloader", ""]
    for sub in roots:
        base = Path(game_dir) / sub if sub else Path(game_dir)
        if not base.is_dir():
            continue
        try:
            for cand in base.iterdir():
                if cand.is_file() and cand.name.lower() == name:
                    return (f"{sub}/{cand.name}" if sub else cand.name)
        except OSError:
            continue
    return None


def replace_loose_file(game_dir: Path, rel_target: str, source_file: Path,
                       message: MessageCallback | None = None) -> Path:
    """Заменяет файл игры (относительный путь) с бэкапом оригинала."""
    from .game import is_game_running
    if is_game_running():
        raise ImgError("Закройте игру перед заменой файлов")
    game_dir = Path(game_dir)
    source = Path(source_file)
    if not source.is_file():
        raise ImgError(f"Файл замены не найден: {source}")
    rel = rel_target.replace("\\", "/").strip("/")
    if not rel or rel.startswith("..") or "/" in rel and ".." in rel.split("/"):
        raise ImgError(f"Небезопасный путь: {rel_target}")
    target = (game_dir / rel).resolve()
    try:
        target.relative_to(game_dir.resolve())
    except ValueError as exc:
        raise ImgError(f"Путь вне каталога игры: {rel_target}") from exc
    if not target.is_file():
        raise ImgError(f"Файл игры не найден: {rel} (замена только существующих файлов)")

    manifest = _load_loose_manifest()
    key = rel.lower()
    if key not in manifest:
        slot = _backup_root() / "loose"
        slot.mkdir(parents=True, exist_ok=True)
        backup = slot / f"{_flat(rel)}.bin"
        if not backup.exists():
            backup.write_bytes(target.read_bytes())
        manifest[key] = {
            "target": rel,
            "abs": str(target),
            "backup": str(backup.relative_to(data_dir())),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        _save_loose_manifest(manifest)
    target.write_bytes(source.read_bytes())
    if message:
        message(f"Заменён файл: {rel}")
    return target


def restore_loose_file(rel_target: str, message: MessageCallback | None = None) -> bool:
    """Возвращает оригинальный файл игры из бэкапа."""
    manifest = _load_loose_manifest()
    key = rel_target.replace("\\", "/").strip("/").lower()
    record = manifest.get(key)
    if not record:
        return False
    backup = Path(record["backup"])
    if not backup.is_absolute():
        backup = data_dir() / backup
    if not backup.is_file():
        raise ImgError(f"Бэкап не найден: {backup}")
    target = Path(record.get("abs") or "")
    if not str(target) or not target.is_file():
        raise ImgError(f"Файл цели не найден: {record.get('target')}")
    target.write_bytes(backup.read_bytes())
    try:
        backup.unlink()
    except OSError:
        pass
    manifest.pop(key, None)
    _save_loose_manifest(manifest)
    if message:
        message(f"Оригинал восстановлен: {record.get('target')}")
    return True


def installed_loose_replacements() -> list[dict]:
    out: list[dict] = []
    for record in _load_loose_manifest().values():
        out.append({
            "target": record.get("target", ""),
            "at": record.get("at", ""),
        })
    out.sort(key=lambda r: r["target"])
    return out
