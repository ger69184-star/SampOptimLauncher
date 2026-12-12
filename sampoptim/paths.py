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


def _steam_roots() -> list[Path]:
    """Каталоги установки Steam (корни, содержащие steamapps)."""
    roots: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg  # noqa: PLC0415

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                raw, _ = winreg.QueryValueEx(key, "SteamPath")
            if isinstance(raw, str) and raw:
                roots.append(Path(raw.replace("/", os.sep)))
        except OSError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            base = os.environ.get(env)
            if base:
                roots.append(Path(base) / "Steam")
        user = os.environ.get("USERPROFILE")
        if user:
            roots.append(Path(user) / "Steam")
    else:
        home = Path.home()
        roots += [home / ".steam" / "steam", home / ".local" / "share" / "Steam"]
    out: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root).lower()
        if key not in seen:
            seen.add(key)
            out.append(root)
    return out


def steam_library_paths() -> list[Path]:
    """Все библиотеки Steam: основной + из steamapps/libraryfolders.vdf.

    Кастомные библиотеки (например ``D:\\SteamLibrary``) не видны в реестре:
    без этого парса автопоиск не находил игру у многих пользователей.
    """
    import re

    libs: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            libs.append(path)

    for root in _steam_roots():
        add(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        try:
            content = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(r'"path"\s*"((?:[^"\\]|\\.)*)"', content):
            value = match.group(1).replace("\\\\", "\\")
            if value:
                add(Path(value))
    return libs


def _drive_gta_candidates() -> list[Path]:
    """Нестандартные расположения игры на всех дисках (Windows)."""
    if sys.platform != "win32":
        return []
    suffixes = (
        "GTA San Andreas",
        "Games\\GTA San Andreas",
        "SteamLibrary\\steamapps\\common\\Grand Theft Auto San Andreas",
        "Steam\\steamapps\\common\\Grand Theft Auto San Andreas",
        "Program Files\\Rockstar Games\\GTA San Andreas",
        "Program Files (x86)\\Rockstar Games\\GTA San Andreas",
    )
    return [
        Path(f"{chr(ord('A') + i)}:\\{suffix}")
        for i in range(26)
        for suffix in suffixes
    ]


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


def _dir_looks_like_gta(name: str) -> bool:
    """Имя каталога похоже на GTA San Andreas (для сканирования дисков)."""
    lowered = name.lower()
    return "gta" in lowered or "san andreas" in lowered or "grand theft" in lowered


def scan_for_game(root: Path, depth: int = 1) -> Path | None:
    """Ищет ``gta_sa.exe`` в root и в подкаталогах (не глубже depth).

    Нужен для нестандартных раскладок вида ``C:\\GTA San Andreas\\SAMP``:
    типовые кандидаты проверяют только сам каталог, а игра лежит уровнем ниже.
    """
    try:
        if (root / GTA_EXE).is_file():
            return root
    except OSError:
        return None
    if depth <= 0:
        return None
    try:
        subs = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return None
    for sub in subs:
        found = scan_for_game(sub, depth - 1)
        if found is not None:
            return found
    return None


def _drive_deep_candidates() -> list[Path]:
    """Каталоги с «GTA»-подобным именем в корнях дисков (Windows)."""
    if sys.platform != "win32":
        return []
    out: list[Path] = []
    for i in range(26):
        root = Path(f"{chr(ord('A') + i)}:\\")
        try:
            if not root.is_dir():
                continue
            for child in root.iterdir():
                if child.is_dir() and _dir_looks_like_gta(child.name):
                    out.append(child)
        except OSError:
            continue
    return out


def find_game_dir() -> Path | None:
    """Автопоиск каталога игры: реестр → Steam → типовые пути → скан дисков.

    Достаточно ``gta_sa.exe``: SA-MP может быть установлен позже — например,
    при удалении лаунчера нужно восстанавливать моды даже без samp.exe.
    """
    candidates = _registry_install_paths() + common_gta_paths()
    candidates += [
        lib / "steamapps" / "common" / "Grand Theft Auto San Andreas"
        for lib in steam_library_paths()
    ]
    candidates += _drive_gta_candidates()
    seen: set[Path] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / GTA_EXE).is_file():
            return resolved
        # Не нашли в самом каталоге — смотрим на уровень ниже
        # (например, C:\\GTA San Andreas\\SAMP\\gta_sa.exe).
        if resolved.is_dir():
            found = scan_for_game(resolved, depth=1)
            if found is not None:
                return found
    # Корни дисков: папки с «GTA»-подобным именем + их подкаталоги.
    for cand in _drive_deep_candidates():
        found = scan_for_game(cand, depth=2)
        if found is not None:
            return found
    return None


def moonloader_dir(game_dir: Path) -> Path:
    return Path(game_dir) / "moonloader"


def optimizer_script_path(game_dir: Path) -> Path:
    return moonloader_dir(game_dir) / "sampoptim.lua"


def optimizer_config_path(game_dir: Path) -> Path:
    return moonloader_dir(game_dir) / "sampoptim_config.json"
