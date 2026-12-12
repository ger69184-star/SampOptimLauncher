"""Установка и удаление компонентов/модов в каталог игры.

Принципы:
  * перед перезаписью любого файла игры создаётся бэкап (только один раз);
  * все действия фиксируются в манифесте ``installed.json`` — по нему
    выполняется точное удаление (только того, что ставил лаунчер);
  * пути внутри архивов проверяются на zip-slip;
  * источники — GitHub (zip-архивы репозиториев/релизов, raw-файлы) или
    файлы, поставляемые вместе с лаунчером.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import github
from .catalog import Catalog, CatalogError, CatalogItem
from .downloader import DownloadError, download_file, download_zip, extract_zip
from .paths import app_dir, backups_dir

MessageCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int], None]


class InstallError(Exception):
    pass


@dataclass
class InstallReport:
    component_id: str
    ok: bool
    files: int = 0
    message: str = ""


def _noop_message(_msg: str) -> None:
    pass


def _noop_progress(_done: int, _total: int) -> None:
    pass


class InstallManager:
    """Управляет установкой/удалением компонентов в каталоге игры."""

    def __init__(self, game_dir: Path, catalog: Catalog,
                 manifest_path: Path | None = None,
                 backup_root: Path | None = None) -> None:
        self.game_dir = Path(game_dir)
        self.catalog = catalog
        self.backup_root = Path(backup_root) if backup_root else backups_dir()
        if manifest_path is None:
            from .paths import data_dir
            manifest_path = data_dir() / "installed.json"
        self.manifest_path = Path(manifest_path)
        self._lock = threading.RLock()
        self._manifest: dict = {"components": {}}
        self._load_manifest()

    # -- манифест ----------------------------------------------------------

    def _load_manifest(self) -> None:
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("components"), dict):
                self._manifest = data
        except (OSError, ValueError):
            self._manifest = {"components": {}}

    def _save_manifest(self) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._manifest, ensure_ascii=False, indent=2)
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(self.manifest_path)

    def installed_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._manifest["components"].keys())

    def is_installed(self, component_id: str) -> bool:
        with self._lock:
            return component_id in self._manifest["components"]

    def installed_files(self, component_id: str) -> list[str]:
        with self._lock:
            entry = self._manifest["components"].get(component_id) or {}
            return [f["path"] for f in entry.get("files", [])]

    # -- путь в игре -------------------------------------------------------

    def _target(self, rel: str) -> Path:
        rel_path = PurePosixPath(rel.replace("\\", "/"))
        if rel_path.is_absolute() or ".." in rel_path.parts:
            raise InstallError(f"Небезопасный путь установки: {rel}")
        target = (self.game_dir / Path(*rel_path.parts)).resolve()
        try:
            target.relative_to(self.game_dir.resolve())
        except ValueError as exc:
            raise InstallError(f"Путь вне каталога игры: {rel}") from exc
        return target

    # -- бэкапы ------------------------------------------------------------

    def _backup(self, component_id: str, target: Path) -> str | None:
        """Копирует существующий файл в бэкап; возвращает относительный путь бэкапа."""
        if not target.exists() or not target.is_file():
            return None
        rel = target.relative_to(self.game_dir.resolve()).as_posix()
        backup_dir = self.backup_root / component_id
        backup_dir.mkdir(parents=True, exist_ok=True)
        flat = rel.replace("/", "__")
        backup_path = backup_dir / flat
        if not backup_path.exists():
            shutil.copy2(target, backup_path)
        return str(backup_path.relative_to(self.backup_root))

    def _record_file(self, component_id: str, rel: str, backup: str | None) -> None:
        entry = self._manifest["components"].setdefault(
            component_id, {"files": [], "installed_at": _now()}
        )
        for existing in entry["files"]:
            if existing["path"] == rel:
                return
        entry["files"].append({"path": rel, "backup": backup})

    # -- установка ---------------------------------------------------------

    def install(
        self,
        component_id: str,
        message: MessageCallback = _noop_message,
        progress: ProgressCallback = _noop_progress,
        cancel_event: threading.Event | None = None,
        with_dependencies: bool = True,
    ) -> InstallReport:
        try:
            self.catalog.component(component_id)
        except CatalogError as exc:
            return InstallReport(component_id, False, message=str(exc))

        plan = self.catalog.dependency_tree(component_id) if with_dependencies else [component_id]
        installed_now = 0
        try:
            for dep_id in plan:
                if cancel_event is not None and cancel_event.is_set():
                    return InstallReport(component_id, False, message="Установка отменена")
                if dep_id != component_id and self.is_installed(dep_id):
                    continue
                dep_item = self.catalog.component(dep_id)
                message(f"Установка: {dep_item.name}")
                count = self._install_one(dep_item, message, progress, cancel_event)
                installed_now += count
            return InstallReport(component_id, True, files=installed_now,
                                 message="Установлено")
        except PermissionError:
            # Папка игры защищена (например, C:\ без прав администратора).
            return InstallReport(
                component_id, False,
                message="Нет прав на запись в папку игры — запустите "
                        "лаунчер от администратора")
        except (InstallError, DownloadError, github.GitHubError, OSError) as exc:
            return InstallReport(component_id, False, message=str(exc))

    def _install_one(
        self,
        item: CatalogItem,
        message: MessageCallback,
        progress: ProgressCallback,
        cancel_event: threading.Event | None,
    ) -> int:
        with self._lock:
            if self.is_installed(item.id) and item.kind != "bundled":
                # Повторная установка обновляет файлы (бэкап уже сделан).
                pass

            with tempfile.TemporaryDirectory(prefix="sampoptim-") as tmp:
                staging = Path(tmp)
                source_kind = item.kind

                if source_kind in ("github_zip", "github_tag_zip"):
                    url = self._zip_url(item)
                    message(f"Скачивание архива {item.repo}…")
                    extract_zip_dir = staging / "src"
                    download_zip(
                        url, extract_zip_dir,
                        strip_top_dir=bool(item.data.get("install", {}).get("strip_top", True)),
                        progress=progress, message=message, cancel_event=cancel_event,
                    )
                    if cancel_event is not None and cancel_event.is_set():
                        raise InstallError("Установка отменена")
                    root = extract_zip_dir
                elif source_kind == "github_release_asset":
                    asset_pattern = item.data.get("asset") or ""
                    url, name = github.resolve_release_asset_url(item.repo, asset_pattern)
                    message(f"Скачивание {name}…")
                    archive = staging / name
                    download_file(url, archive, progress=progress,
                                  message=message, cancel_event=cancel_event)
                    if cancel_event is not None and cancel_event.is_set():
                        raise InstallError("Установка отменена")
                    extract_zip_dir = staging / "src"
                    extract_zip(
                        archive, extract_zip_dir,
                        strip_top_dir=bool(item.data.get("install", {}).get("strip_top", True)),
                        message=message,
                    )
                    root = extract_zip_dir
                elif source_kind == "github_file":
                    rel_path = str(item.data.get("path") or "")
                    if not rel_path:
                        raise InstallError(f"{item.id}: не указан путь файла")
                    message(f"Скачивание {Path(rel_path).name}…")
                    content = github.fetch_file(item.repo, rel_path,
                                                ref=str(item.data.get("ref") or "HEAD"))
                    target_rel = item.data.get("target")
                    if target_rel:
                        # Одиночный файл: пишем сразу по адресу из каталога.
                        dest = self._target(str(target_rel))
                        backup = self._backup_before_write(item.id, dest)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(content)
                        self._record_file(
                            item.id,
                            dest.relative_to(self.game_dir.resolve()).as_posix(),
                            backup,
                        )
                        self._finalize_component(item)
                        return 1
                    root = staging / "src"
                    root.mkdir(parents=True, exist_ok=True)
                    (root / Path(rel_path).name).write_bytes(content)
                elif source_kind == "bundled":
                    rel_bundle = str(item.data.get("bundle") or "")
                    bundle_path = app_dir() / "resources" / rel_bundle
                    if not bundle_path.is_file():
                        bundle_path = Path(__file__).resolve().parent.parent / "resources" / rel_bundle
                    if not bundle_path.is_file():
                        raise InstallError(f"Файл лаунчера не найден: {rel_bundle}")
                    root = staging / "src"
                    root.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bundle_path, root / Path(rel_bundle).name)
                elif source_kind == "url":
                    url = str(item.data.get("url") or "")
                    if not url:
                        raise InstallError(f"{item.id}: не указан URL")
                    target_rel = item.data.get("target")
                    if target_rel:
                        message(f"Скачивание {item.name}…")
                        dest = self._target(str(target_rel))
                        backup = self._backup_before_write(item.id, dest)
                        download_file(url, dest, progress=progress,
                                      message=message, cancel_event=cancel_event)
                        if cancel_event is not None and cancel_event.is_set():
                            dest.unlink(missing_ok=True)
                            raise InstallError("Установка отменена")
                        self._record_file(
                            item.id,
                            dest.relative_to(self.game_dir.resolve()).as_posix(),
                            backup,
                        )
                        self._finalize_component(item)
                        return 1
                    message(f"Скачивание {url}…")
                    archive = staging / "download.zip"
                    result = download_file(url, archive, progress=progress,
                                           message=message, cancel_event=cancel_event)
                    if result.cancelled:
                        raise InstallError("Установка отменена")
                    root = staging / "src"
                    extract_zip(archive, root, strip_top_dir=True, message=message)
                else:
                    raise InstallError(f"{item.id}: неизвестный источник {source_kind}")

                return self._apply_entries(item, root, message)
        # ---

    def _zip_url(self, item: CatalogItem) -> str:
        repo = str(item.data.get("repo") or "")
        if item.kind == "github_tag_zip":
            tag = str(item.data.get("tag") or "")
            if not tag:
                release = github.latest_release(repo)
                tag = str(release.get("tag_name") or "")
                if not tag:
                    # Fallback: ветка по умолчанию.
                    return github.repo_zip_url(repo, str(item.data.get("ref") or "HEAD"))
            return github.repo_zip_url(repo, tag)
        return github.repo_zip_url(repo, str(item.data.get("ref") or "HEAD"))

    def _apply_entries(self, item: CatalogItem, root: Path, message: MessageCallback) -> int:
        install_spec = item.data.get("install") or {}
        entries = install_spec.get("entries")
        if not entries:
            if item.data.get("target"):
                # Одиночный файл из staging (имя = имя источника).
                src_files = [p for p in root.iterdir() if p.is_file()] if root.is_dir() else []
                if len(src_files) == 1:
                    entries = [{"from": src_files[0].name, "to": str(item.data["target"])}]
            if not entries:
                # Generic: скопировать всё из root в каталог игры.
                entries = [{"from": ".", "to": "."}]
        written = 0
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            src_rel = str(entry.get("from") or "")
            dst_rel = str(entry.get("to") or src_rel)
            exclude = [str(e) for e in (entry.get("exclude") or [])]
            overwrite = bool(entry.get("overwrite", True))
            src = root if src_rel == "." else root / src_rel
            if not src.exists():
                message(f"Пропуск (не найдено в архиве): {src_rel}")
                continue
            if src.is_dir():
                written += self._copy_tree(item.id, src, dst_rel, exclude, overwrite, message)
            else:
                written += self._copy_file(item.id, src, dst_rel, overwrite)
        self._prune_empty_dirs()
        self._finalize_component(item)
        return written

    def _finalize_component(self, item: CatalogItem) -> None:
        with self._lock:
            entry = self._manifest["components"].setdefault(
                item.id, {"files": [], "installed_at": _now()}
            )
            entry["name"] = item.name
            self._save_manifest()

    def _copy_tree(self, component_id: str, src: Path, dst_rel: str,
                   exclude: list[str], overwrite: bool, message: MessageCallback) -> int:
        count = 0
        for path in sorted(src.rglob("*")):
            if not path.is_file():
                continue
            rel_inside = path.relative_to(src).as_posix()
            if _is_excluded(rel_inside, exclude):
                continue
            target_rel = f"{dst_rel.rstrip('/')}/{rel_inside}" if dst_rel not in (".", "") else rel_inside
            count += self._copy_file(component_id, path, target_rel, overwrite)
        return count

    def _copy_file(self, component_id: str, src: Path, target_rel: str,
                   overwrite: bool) -> int:
        target = self._target(target_rel)
        if target.exists() and not overwrite:
            return 0
        # Бэкап ОРИГИНАЛА — строго до записи нового файла.
        backup = self._backup_before_write(component_id, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        self._record_file(
            component_id,
            target.relative_to(self.game_dir.resolve()).as_posix(),
            backup,
        )
        return 1

    def _backup_before_write(self, component_id: str, target: Path) -> str | None:
        """Бэкап существующего файла (если он ещё не был сохранён в манифесте)."""
        if not target.exists() or not target.is_file():
            return None
        rel = target.relative_to(self.game_dir.resolve()).as_posix()
        with self._lock:
            entry = self._manifest["components"].get(component_id)
            if entry:
                for f in entry.get("files", []):
                    if f["path"] == rel:
                        return f.get("backup")  # бэкап уже есть в манифесте
        return self._backup(component_id, target)

    def _prune_empty_dirs(self) -> None:
        """Удаляет пустые каталоги внутри игры (кроме корня)."""
        root = self.game_dir.resolve()
        for path in sorted(root.rglob("*"), reverse=True):
            if path.is_dir() and path != root:
                try:
                    path.rmdir()
                except OSError:
                    pass

    # -- удаление ----------------------------------------------------------

    def uninstall(self, component_id: str, message: MessageCallback = _noop_message) -> InstallReport:
        with self._lock:
            entry = self._manifest["components"].get(component_id)
            if entry is None:
                return InstallReport(component_id, False, message="Не установлен")
            removed = 0
            for record in list(entry.get("files", [])):
                rel = str(record.get("path") or "")
                try:
                    target = self._target(rel)
                except InstallError:
                    continue
                backup_rel = record.get("backup")
                restored = False
                if backup_rel:
                    backup_path = self.backup_root / str(backup_rel)
                    if backup_path.is_file():
                        try:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(backup_path, target)
                            backup_path.unlink(missing_ok=True)
                            restored = True
                        except OSError:
                            restored = False
                if not restored and target.is_file():
                    try:
                        target.unlink()
                        removed += 1
                    except OSError:
                        message(f"Не удалось удалить: {rel}")
                elif restored:
                    removed += 1
            # Удаляем бэкапы компонента и запись из манифеста.
            backup_dir = self.backup_root / component_id
            if backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
            del self._manifest["components"][component_id]
            self._save_manifest()
            self._prune_empty_dirs()
            return InstallReport(component_id, True, files=removed,
                                 message="Удалено" if removed else "Удалено (файлов не было)")

    def uninstall_all(self, message: MessageCallback = _noop_message) -> list[InstallReport]:
        reports: list[InstallReport] = []
        for component_id in reversed(self.installed_ids()):
            reports.append(self.uninstall(component_id, message=message))
        return reports


def _is_excluded(rel_inside: str, exclude: list[str]) -> bool:
    """Совпадение с списком exclude: по префиксу пути или по имени первого сегмента."""
    parts = rel_inside.split("/")
    for rule in exclude:
        rule = rule.strip("/")
        if not rule:
            continue
        if rel_inside == rule or rel_inside.startswith(rule + "/"):
            return True
        if parts[0] == rule:
            return True
    return False


def _now() -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def consistency_warnings(game_dir: Path, catalog: Catalog,
                         manifest_path: Path | None = None) -> list[str]:
    """Несогласованность установленных компонентов по манифесту.

    Например, SAMPFUNCS мог быть установлен раньше, чем в каталоге
    появился CLEO: без него SAMPFUNCS молча не загрузится — игрок не
    увидит фирменную заставку и решит, что «мод не работает».
    """
    try:
        mgr = InstallManager(Path(game_dir), catalog, manifest_path)
        installed = set(mgr.installed_ids())
    except Exception:
        return []
    out: list[str] = []
    for cid in sorted(installed):
        try:
            item = catalog.component(cid)
        except Exception:
            continue
        for req in item.requires:
            if req in installed:
                continue
            try:
                req_name = catalog.component(req).name
            except Exception:
                req_name = req
            out.append(
                f"«{item.name}» установлен, а «{req_name}» — нет: "
                "без него не заработает."
            )
    return out
