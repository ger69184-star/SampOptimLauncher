"""Запуск игры, наблюдение за процессом и «скрытие» лаунчера.

Пока игра (gta_sa.exe) запущена, лаунчер может быть скрыт; когда игра
закрывается — окно снова показывается. Сигнал «показать окно» (второй
запуск лаунчера) передаётся через файл-запрос, который скрытое окно
проверяет раз в секунду.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .paths import data_dir
from .query import ServerInfo

GAME_EXE = "gta_sa.exe"
SAMP_EXE = "samp.exe"

SHOW_REQUEST_FILE = "show.request"


# ---------------------------------------------------------------------------
# Команда запуска
# ---------------------------------------------------------------------------

def build_samp_command(game_dir: Path, server: ServerInfo | None,
                       nickname: str, password: str = "") -> list[str]:
    """Собирает командную строку samp.exe.

    SA-MP принимает первый аргумент вида ``ip:port`` и опции
    ``-n ник`` / ``-z пароль`` (проверено на 0.3.7).
    """
    samp = Path(game_dir) / SAMP_EXE
    cmd = [str(samp)]
    if server is not None:
        cmd.append(f"{server.ip}:{server.port}")
    cmd += ["-n", nickname or "Player"]
    if password:
        cmd += ["-z", password]
    return cmd


def launch_game(game_dir: Path, server: ServerInfo | None, nickname: str,
                password: str = "", cwd: Path | None = None) -> subprocess.Popen:
    """Запускает samp.exe (при необходимости — с подключением к серверу)."""
    cmd = build_samp_command(game_dir, server, nickname, password)
    exe = Path(cmd[0])
    if not exe.is_file():
        raise FileNotFoundError(f"SA-MP не найден: {exe}")
    kwargs: dict = {
        "cwd": str(cwd or game_dir),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        # Не создавать лишнее окно консоли.
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(cmd, **kwargs)


# ---------------------------------------------------------------------------
# Процессы
# ---------------------------------------------------------------------------

def _iter_processes_win() -> set[str]:
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    names: set[str] = set()
    for line in out.splitlines():
        if not line.strip():
            continue
        # "name.exe","1234","Console","1","12 345 КБ"
        parts = line.split('","')
        if parts:
            names.add(parts[0].strip('"').lower())
    return names


def _iter_processes_posix() -> set[str]:
    try:
        out = subprocess.run(["ps", "-A", "-o", "comm="],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.strip().lower() for line in out.splitlines() if line.strip()}


def list_process_names() -> set[str]:
    """Имена запущенных процессов (в нижнем регистре)."""
    if sys.platform == "win32":
        return _iter_processes_win()
    return _iter_processes_posix()


def is_game_running(process_names: set[str] | None = None) -> bool:
    names = list_process_names() if process_names is None else process_names
    return GAME_EXE in names


def is_samp_running(process_names: set[str] | None = None) -> bool:
    names = list_process_names() if process_names is None else process_names
    return SAMP_EXE in names


class GameWatcher:
    """Фоновый поток: ждёт, пока игра завершится, и зовёт callback.

    Работает в два этапа:
      1. ждёт появления gta_sa.exe (после запуска из лаунчера);
      2. ждёт исчезновения gta_sa.exe → callback().
    """

    def __init__(self, on_game_exited: Callable[[], None],
                 interval: float = 2.0,
                 appear_timeout: float = 120.0) -> None:
        self.on_game_exited = on_game_exited
        self.interval = interval
        self.appear_timeout = appear_timeout
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="game-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=self.interval + 1.0)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _run(self) -> None:
        # Этап 1: ждём появления игры (не дольше appear_timeout).
        deadline = time.monotonic() + self.appear_timeout
        appeared = False
        while not self._stop.is_set():
            if is_game_running():
                appeared = True
                break
            if time.monotonic() > deadline:
                break
            self._stop.wait(self.interval)
        if not appeared:
            # Игра так и не появилась — сообщаем, что «сеанс» закончен.
            self.on_game_exited()
            return
        # Этап 2: ждём завершения.
        while not self._stop.is_set():
            if not is_game_running():
                self.on_game_exited()
                return
            self._stop.wait(self.interval)


# ---------------------------------------------------------------------------
# Сигнал «показать окно» (второй экземпляр лаунчера)
# ---------------------------------------------------------------------------

def show_request_path() -> Path:
    return data_dir() / SHOW_REQUEST_FILE


def request_show() -> None:
    try:
        show_request_path().write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def pop_show_request() -> bool:
    """True, если был запрос на показ (файл удалён)."""
    path = show_request_path()
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Приоритет процесса лаунчера (меньше нагрузка на ПК в фоне)
# ---------------------------------------------------------------------------

_priority_state = {"low": None}


def set_idle_priority(low: bool) -> bool:
    """Переключает приоритет текущего процесса: low=True → BELOW_NORMAL."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        PROCESS_SET_INFORMATION = 0x0200
        PROCESS_QUERY_INFORMATION = 0x0400
        handle = kernel32.OpenProcess(
            PROCESS_SET_INFORMATION | PROCESS_QUERY_INFORMATION, False, os.getpid()
        )
        if not handle:
            return False
        if low:
            value = 0x00000080  # BELOW_NORMAL_PRIORITY_CLASS
        else:
            value = 0x00000020  # NORMAL_PRIORITY_CLASS
        ok = bool(kernel32.SetPriorityClass(handle, value))
        kernel32.CloseHandle(handle)
        if ok:
            _priority_state["low"] = low
        return ok
    except Exception:
        return False


def current_memory_mb() -> float:
    """Сколько памяти использует лаунчер (МБ), для статус-бара."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()  # type: ignore[attr-defined]
            if ctypes.windll.psapi.GetProcessMemoryInfo(  # type: ignore[attr-defined]
                handle, ctypes.byref(counters), counters.cb
            ):
                return counters.WorkingSetSize / (1024 * 1024)
        else:
            status = Path(f"/proc/{os.getpid()}/status")
            for line in status.read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return 0.0
