"""Применение настроек оптимизации.

Два уровня:
  1. Файлы игры (безопасно, сразу):
     - ``samp.cfg`` (User Files) — лимит FPS клиента SA-MP;
  2. Игра (Lua-скрипт sampoptim.lua читает ``moonloader/sampoptim_config.json``
     и применяет в рантайме: дальность прорисовки, туман, частицы, тени,
     пост-обработка, облака, вода, ночное освещение, цветовой фильтр).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .config import OptimizeSettings
from .paths import optimizer_config_path, optimizer_script_path


def _known_documents_dir() -> str | None:
    """Реальный папка «Документы» через SHGetKnownFolderPath (Windows).

    Обходит перенаправления OneDrive/ручные Known Folders: переменная
    USERPROFILE\\Documents часто НЕ является папкой документов — из-за
    этого samp.cfg (fpslimit) не находился и лимит FPS не применялся.
    """
    import sys

    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_uint8 * 8),
            ]

        # FOLDERID_Documents = FDD39AD0-238F-46AF-ADB4-6C85480369C7
        folder_id = GUID(
            0xFDD39AD0, 0x238F, 0x46AF,
            (0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7),
        )
        shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(GUID), wintypes.DWORD,
            wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ptr = ctypes.c_void_p()
        hr = shell32.SHGetKnownFolderPath(
            ctypes.byref(folder_id), 0, None, ctypes.byref(ptr))
        if hr != 0 or not ptr.value:
            return None
        path = ctypes.wstring_at(ptr.value)
        ctypes.windll.ole32.CoTaskMemFree(ptr)  # type: ignore[attr-defined]
        return path or None
    except Exception:
        return None


# Кандидаты на каталог User Files (там лежит samp.cfg с fpslimit).
def user_files_candidates(game_dir: Path) -> list[Path]:
    game_dir = Path(game_dir)
    out: list[Path] = []
    import os
    import sys

    docs = _known_documents_dir()
    if not docs:
        if sys.platform == "win32":
            base = os.environ.get("USERPROFILE")
            docs = str(Path(base) / "Documents") if base else None
        else:
            docs = os.environ.get("XDG_DOCUMENTS_DIR") or str(
                Path.home() / "Documents")
    if docs:
        out.append(Path(docs) / "GTA San Andreas User Files")
    # Поблизости от игры (некоторые сборки).
    out.append(game_dir.parent / "GTA San Andreas User Files")
    out.append(game_dir / "GTA San Andreas User Files")
    return out


def find_samp_cfg(game_dir: Path) -> Path | None:
    for base in user_files_candidates(game_dir):
        cfg = base / "SAMP" / "samp.cfg"
        if cfg.is_file():
            return cfg
    return None


def apply_fps_limit(game_dir: Path, fps_limit: int) -> Path | None:
    """Выставляет fpslimit в samp.cfg (если файл найден). Возвращает путь или None.

    fpslimit SA-MP: 0 = без лимита; стандартные значения 30/60/100...
    """
    cfg = find_samp_cfg(game_dir)
    if cfg is None:
        return None
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    line = f"fpslimit={int(fps_limit)}"
    if re.search(r"(?m)^fpslimit\s*=\s*\d+\s*$", text):
        new_text = re.sub(r"(?m)^fpslimit\s*=\s*\d+\s*$", line, text, count=1)
    else:
        new_text = text.rstrip("\r\n") + ("\n" if text and not text.endswith("\n") else "") + line + "\n"
    if new_text != text:
        try:
            cfg.write_text(new_text, encoding="utf-8")
        except OSError:
            return None
    return cfg


def write_optimizer_config(game_dir: Path, settings: OptimizeSettings) -> Path:
    """Пишет JSON-конфиг для Lua-скрипта (читается в игре, обновляется на лету)."""
    settings = settings.validate()
    path = optimizer_config_path(game_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "version": 1,
        "far_clip": settings.far_clip,
        "fog_start": settings.fog_start,
        "particles": bool(settings.particles),
        "shadows": bool(settings.shadows),
        "postfx": bool(settings.postfx),
        "clouds": settings.clouds,
        "water_saturation": settings.water_saturation,
        "night_glow": settings.night_glow,
        "color_filter": settings.color_filter,
        "fps_limit": settings.fps_limit,
        "stable_input": bool(settings.stable_input),
        "fps_overlay": bool(settings.fps_overlay),
        "low_latency": bool(settings.low_latency),
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def apply_all(game_dir: Path, settings: OptimizeSettings,
              need_script: bool = True) -> dict[str, Any]:
    """Применяет всё файловое + готовит конфиг для игры.

    Возвращает отчёт: что записано/пропущено.
    """
    report: dict[str, Any] = {"config": None, "fps_cfg": None, "script": None}
    report["config"] = str(write_optimizer_config(game_dir, settings))
    fps_path = apply_fps_limit(game_dir, settings.fps_limit)
    report["fps_cfg"] = str(fps_path) if fps_path else None
    if need_script:
        script = optimizer_script_path(game_dir)
        report["script"] = str(script) if script.is_file() else None
    return report


def config_snapshot(game_dir: Path) -> dict[str, Any] | None:
    """Текущий конфиг в игре (для отображения в UI), если есть."""
    path = optimizer_config_path(game_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
