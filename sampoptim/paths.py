"""Размещение данных приложения и определение путей GTA San Andreas / SA-MP.

Данные приложения хранятся в %APPDATA%\\SampOptimLauncher (Windows) или
~/.local/share/SampOptimLauncher (Linux, для тестов). Если рядом с программой
лежит файл ``portable.flag`` — включается переносной режим, и данные
сохраняются в подпапке ``data`` рядом с программой.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME

PORTABLE_FLAG = "portable.flag"


def app_dir() -> Path:
    """Каталог исполняемого файла (или пакета при запуске из исходников)."""
    if getattr(sys, "frozen", False):  # PyInstaller
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Каталог для настроек, кэша и журналов."""
    if (app_dir() / PORTABLE_FLAG).exists():
        base = app_dir() / "data"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def cache_dir() -> Path:
    p = data_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return data_dir() / "config.json"


def backups_dir() -> Path:
    """Бэкапы файлов игры, которые лаунчер перезаписывает при установке модов."""
    p = data_dir() / "backups"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------------------
# Поиск GTA San Andreas
# ---------------------------------------------------------------------------

GTA_EXE = "gta_sa.exe"
SAMP_EXE = "samp.exe"


def _registry_install_paths() -> list[Path]:
    """Пути установки GTA SA из реестра Windows (если доступны)."""
    if sys.platform != "win32":
        return []
    import winreg  # noqa: PLC0415  (только Windows)

    candidates: list[tuple[str, str]] = [
        (r"SOFTWARE\WOW6432Node\Rockstar Games\GTA San Andreas", "Installed Path"),
        (r"SOFTWARE\Rockstar Games\GTA San Andreas", "Installed Path"),
        (r"SOFTWARE\WOW6432Node\Steam\Apps\12120", "InstallPath"),
        (r"SOFTWARE\Steam\Apps\12120", "InstallPath"),
        (r"SOFTWARE\WOW6432Node\Rockstar Games\Grand Theft Auto San Andreas", "Installed Path"),
    ]
    out: list[Path] = []
    for subkey, value in candidates:
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    raw, _ = winreg.QueryValueEx(key, value)
            except OSError:
                continue
            if isinstance(raw, str) and raw:
                out.append(Path(raw))
    return out


def common_gta_paths() -> list[Path]:
    """Распространённые каталоги GTA SA (в порядке приоритета)."""
    paths: list[Path] = []
    if sys.platform == "win32":
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            root = os.environ.get(env)
            if root:
                paths.append(Path(root) / "Rockstar Games" / "GTA San Andreas")
                paths.append(Path(root) / "Steam" / "steamapps" / "common" / "Grand Theft Auto San Andreas")
        user = os.environ.get("USERPROFILE")
        if user:
            paths.append(Path(user) / "Steam" / "steamapps" / "common" / "Grand Theft Auto San Andreas")
    else:
        home = Path.home()
        paths += [
            home / ".wine" / "drive_c" / "Program Files (x86)" / "Rockstar Games" / "GTA San Andreas",
            home / ".steam" / "steam" / "steamapps" / "common" / "Grand Theft Auto San Andreas",
        ]
    return paths


def is_game_dir(path: Path | str | None) -> bool:
    """True, если каталог выглядит как установка GTA SA с SA-MP."""
    if not path:
        return False
    p = Path(path)
    return (p / GTA_EXE).is_file() and (p / SAMP_EXE).is_file()


def find_game_dir() -> Path | None:
    """Автопоиск каталога игры: реестр → типовые пути."""
    seen: set[Path] = set()
    for cand in _registry_install_paths() + common_gta_paths():
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if is_game_dir(resolved):
            return resolved
    return None


def moonloader_dir(game_dir: Path) -> Path:
    return Path(game_dir) / "moonloader"


def optimizer_script_path(game_dir: Path) -> Path:
    return moonloader_dir(game_dir) / "sampoptim.lua"


def optimizer_config_path(game_dir: Path) -> Path:
    return moonloader_dir(game_dir) / "sampoptim_config.json"
