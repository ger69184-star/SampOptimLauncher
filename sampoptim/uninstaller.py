"""Полное удаление лаунчера: моды → данные → сама программа."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import APP_NAME, __version__
from .paths import app_dir, data_dir, optimizer_config_path, optimizer_script_path


def remove_data_dir() -> None:
    """Удаляет данные лаунчера, но СОХРАНЯЕТ config.json.

    В config.json — избранные/импортированные серверы, история и
    настройки пользователя: при обновлении лаунчера (удаление старой
    версии + установка новой) эти данные не должны теряться.
    """
    base = data_dir()
    if not base.exists():
        return
    for child in base.iterdir():
        if child.name == "config.json":
            continue
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink()
        except OSError:
            pass


def remove_uninstall_entry() -> None:
    """Удалить запись из «Установка и удаление программ» (портативная копия).

    Запись создаётся install_uninstall_entry(); Inno-копия управляет своей
    записью сама. Идемпотентно, отсутствие ключа — не ошибка.
    """
    if sys.platform != "win32":
        return
    try:
        import winreg  # noqa: PLC0415

        key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
        except OSError:
            pass
    except ImportError:
        pass


def remove_optimizer_files(game_dir: Path | None) -> None:
    """Удалить скрипт оптимизации и его конфиг из moonloader (только наши).

    Компоненты из каталога модов удаляет InstallManager; sampoptim.lua
    ставится отдельно (вкладка «Оптимизация») и при «Полном удалении»
    иначе оставался в игре.
    """
    if game_dir is None:
        return
    for path in (optimizer_script_path(game_dir), optimizer_config_path(game_dir)):
        try:
            path.unlink()
        except OSError:
            pass


def _spawn_self_delete(target: Path) -> bool:
    """Создаёт .bat, который удалит каталог после выхода программы (Windows).

    Путь передаётся через переменную окружения (Unicode), а не текстом .bat:
    так каталог с любыми символами в имени удаляется надёжно. Задержка —
    через ping: `timeout` не работает с перенаправленным stdin.
    """
    if sys.platform != "win32":
        return False
    try:
        fd, bat_path = tempfile.mkstemp(prefix="sampoptim_uninstall_", suffix=".bat")
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write("@echo off\r\n")
            handle.write("ping -n 3 127.0.0.1 >nul\r\n")
            handle.write('rd /s /q "%SAMPUNINSTALL_TARGET%"\r\n')
            handle.write('del "%~f0"\r\n')
        env = dict(os.environ)
        env["SAMPUNINSTALL_TARGET"] = str(target)
        subprocess.Popen(
            [bat_path], shell=True,
            env=env,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        return True
    except OSError:
        return False


def start_full_uninstall(
    game_dir: Path | None, catalog, *, remove_files: bool = True
) -> str | None:
    """Выполняет полное удаление. Возвращает текст ошибки или None.

    Порядок:
      1. удалить установленные компоненты из игры (восстановить бэкапы)
         и скрипт оптимизации;
      2. удалить данные лаунчера (настройки, кэш, бэкапы) и запись
         из «Установка и удаление программ»;
      3. если это установленная копия — запустить удаление самих файлов.

    ``remove_files=False`` — вызов из уже работающего деинсталлятора Inno
    (--from-uninstaller): файлы удалит он, повторный запуск недопустим.
    """
    # 1. Моды в игре.
    if game_dir is not None:
        try:
            from .installer import InstallManager

            manager = InstallManager(game_dir, catalog)
            if manager.installed_ids():
                manager.uninstall_all()
        except Exception as exc:  # noqa: BLE001 — не прерываем удаление
            # Продолжаем: данные и программа всё равно должны удалиться.
            print(f"[uninstall] не удалось удалить моды: {exc}", file=sys.stderr)
        remove_optimizer_files(game_dir)

    # 2. Данные.
    try:
        remove_data_dir()
    except OSError as exc:
        return f"Не удалось удалить данные: {exc}"
    remove_uninstall_entry()

    # 3. Сами файлы программы.
    if not remove_files:
        return None
    if not getattr(sys, "frozen", False):
        # Запуск из исходников — папку репозитория не трогаем!
        return None

    target = app_dir()
    # Если рядом лежит деинсталлятор Inno Setup — доверяем ему.
    unins = target / "unins000.exe"
    if unins.is_file():
        try:
            subprocess.Popen(
                [str(unins), "/VERYSILENT", "/NORESTART", "/SP-"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
            )
            return None
        except OSError:
            pass  # Падаем на общий механизм.
    if _spawn_self_delete(target):
        return None
    return "Не удалось запустить удаление файлов — удалите папку вручную."


def install_uninstall_entry() -> None:
    """Регистрация в «Установка и удаление программ» Windows (реестр).

    Вызывается при первом запуске переносной (не-installer) копии; для
    установленной через Inno Setup копии запись уже создаётся самим
    установщиком (unins000.exe), дубликат не нужен. Записи идемпотентны.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    app_path = app_dir()
    if (app_path / "unins000.exe").is_file():
        return  # установленная копия — запись сделает Inno Setup
    try:
        import winreg

        exe = str(Path(sys.executable).resolve())
        key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, __version__)
            winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "SampOptimLauncher")
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(app_path))
            winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, exe)
            winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ,
                              f'"{exe}" --uninstall')
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
    except OSError:
        pass
