"""Запуск игры, наблюдение за процессом и «скрытие» лаунчера.

Пока игра (gta_sa.exe) запущена, лаунчер может быть скрыт; когда игра
закрывается — окно снова показывается. Сигнал «показать окно» (второй
запуск лаунчера) передаётся через файл-запрос, который скрытое окно
проверяет раз в секунду.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .paths import data_dir
from .query import ServerInfo

GAME_EXE = "gta_sa.exe"
SAMP_EXE = "samp.exe"

SHOW_REQUEST_FILE = "show.request"


# ---------------------------------------------------------------------------
# Команда запуска
# ---------------------------------------------------------------------------

def resolve_ipv4(host: str) -> str:
    """Приводит адрес сервера к IPv4 — samp.exe понимает только его.

    Первый аргумент командной строки SA-MP парсится строго как IPv4
    (см. open.mp forum: иначе клиент пытается подключиться к «:7777»).
    Доменные имена (one.moster.ru) разрешаем заранее.
    """
    try:
        socket.inet_aton(host)
        return host                      # уже IPv4 — без сети
    except OSError:
        pass
    try:
        return socket.gethostbyname(host)
    except OSError as exc:
        raise ValueError(
            f"Не удалось разрешить имя сервера «{host}» — "
            "проверьте адрес или подключение к интернету"
        ) from exc


def validate_nickname(nick: str) -> str | None:
    """Причина, по которой сервер отклонит ник (None — ник годен).

    Правила SA-MP: 3–20 символов, только латиница a-z A-Z, цифры 0-9
    и знаки ``_ [ ] . -`` плюс пробел. Кириллица — самая частая причина
    CONNECTION REJECTED: Unacceptable NickName.
    """
    n = (nick or "").strip()
    if len(n) < 3:
        return "нужно минимум 3 символа"
    if len(n) > 20:
        return "не больше 20 символов"
    if not all(ch.isascii() and (ch.isalnum() or ch in "_[]-. ") for ch in n):
        return ("разрешена только латиница (a-z, A-Z), цифры (0-9) "
                "и знаки _ [ ] . - плюс пробел")
    return None


def build_samp_command(game_dir: Path, server: ServerInfo | None,
                       nickname: str, password: str = "") -> list[str]:
    """Собирает командную строку samp.exe.

    SA-MP принимает первый аргумент вида ``ip:port`` (только IPv4 —
    домены заранее разрешаются в ``resolve_ipv4``) и опции
    ``-n ник`` / ``-z пароль`` (проверено на 0.3.7).
    """
    samp = Path(game_dir) / SAMP_EXE
    cmd = [str(samp)]
    if server is not None:
        cmd.append(f"{resolve_ipv4(server.ip)}:{server.port}")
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
                 appear_timeout: float = 30.0,
                 on_game_appeared: Callable[[], None] | None = None) -> None:
        self.on_game_exited = on_game_exited
        self.on_game_appeared = on_game_appeared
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
        # Игра запущена: CPU-буст/питание (если подключено) — в этом же
        # потоке, чтобы не блокировать UI.
        if self.on_game_appeared is not None:
            try:
                self.on_game_appeared()
            except Exception:
                pass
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

# Классы приоритета процессов Windows (winbase.h).
NORMAL_PRIORITY_CLASS = 0x00000020
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000  # НЕ 0x80 — это HIGH!
HIGH_PRIORITY_CLASS = 0x00000080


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
            value = BELOW_NORMAL_PRIORITY_CLASS
        else:
            value = NORMAL_PRIORITY_CLASS
        ok = bool(kernel32.SetPriorityClass(handle, value))
        kernel32.CloseHandle(handle)
        if ok:
            _priority_state["low"] = low
        return ok
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Максимум CPU для игры: приоритет, P-ядра (гибридные CPU), схема питания
# ---------------------------------------------------------------------------

_POWER_STATE: dict[str, str | None] = {"prev_scheme": None}

# Схемы питания Windows (GUID постоянны, независимо от языка).
_HIGH_PERF_SCHEME = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"  # Высокая производительность
_ULTIMATE_SCHEME = "e9a42b02-d5df-448d-aa00-03f14749eb61"   # Ultimate Performance


def _run_powercfg(args: list[str]) -> str | None:
    """powercfg без окна: stdout при returncode=0, иначе None.

    Судить об успехе по returncode, а не по stdout: ``powercfg /setactive``
    молча завершается с кодом 0 — по «непустому stdout» успешное
    переключение считалось бы ошибкой и схема не откатывалась бы.
    """
    try:
        out = subprocess.run(
            ["powercfg", *args],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (out.stdout or "") if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _active_scheme_guid() -> str | None:
    import re
    out = _run_powercfg(["/getactivescheme"]) or ""
    match = re.search(
        r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})",
        out,
    )
    return match.group(1).lower() if match else None


def _scheme_exists(guid: str) -> bool:
    return guid.lower() in (_run_powercfg(["/list"]) or "").lower()


def switch_to_performance_power_plan() -> str | None:
    """Включает схему «Высокая производительность» (или Ultimate, если есть).

    Возвращает GUID предыдущей схемы (для restore_power_plan), None —
    ничего не менялось. Смена активной схемы доступна без администратора.
    """
    if sys.platform != "win32":
        return None
    if _POWER_STATE.get("prev_scheme"):
        return _POWER_STATE["prev_scheme"]  # уже переключены
    prev = _active_scheme_guid()
    if not prev:
        return None
    for guid in (_ULTIMATE_SCHEME, _HIGH_PERF_SCHEME):
        if guid != prev and _scheme_exists(guid):
            if _run_powercfg(["/setactive", guid]) is not None:
                _POWER_STATE["prev_scheme"] = prev
                return prev
    return None


def restore_power_plan() -> None:
    """Возвращает схему питания, активную до переключения (если меняли)."""
    prev = _POWER_STATE.pop("prev_scheme", None)
    if prev and sys.platform == "win32":
        _run_powercfg(["/setactive", prev])


def parse_pcore_mask(data: bytes) -> tuple[int | None, bool]:
    """Разбор буфера GetSystemCpuSetInformation → (маска P-ядер, гибридность).

    EfficiencyClass: чем ВЫШЕ значение, тем производительнее ядро
    (MS Learn: «higher numerical values … faster but less power-efficient»),
    т.е. P-ядра имеют максимальный класс (обычно 1), E-ядра — 0.
    Собирает ядра с максимальным классом. На не-гибридных CPU (все классы 0)
    возвращает (None, False) — affinity не трогаем.
    """
    import struct

    offset = 0
    entries: list[tuple[int, int]] = []  # (логический индекс, класс)
    while offset + 8 <= len(data):
        entry_size, entry_type = struct.unpack_from("<II", data, offset)
        if entry_size < 8:
            break
        if entry_type == 0 and entry_size >= 20:  # CpuSet
            logical_index = data[offset + 14]
            efficiency = data[offset + 18]
            entries.append((logical_index, efficiency))
        offset += entry_size
    if not entries:
        return None, False
    max_class = max(eff for _, eff in entries)
    if max_class == 0:
        return None, False  # не гибридная система
    mask = 0
    for idx, eff in entries:
        if eff == max_class and idx < 64:
            mask |= 1 << idx
    return (mask or None), True


def _performance_cpu_mask() -> int | None:
    """Маска логических процессоров P-ядер (гибридные CPU) или None."""
    import ctypes

    if sys.platform != "win32":
        return None
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        returned = ctypes.c_ulong(0)
        kernel32.GetSystemCpuSetInformation(
            None, 0, ctypes.byref(returned), None, 0)
        size = returned.value
        if size <= 0 or size > (1 << 20):
            return None
        buf = ctypes.create_string_buffer(size)
        if not kernel32.GetSystemCpuSetInformation(
                buf, size, ctypes.byref(returned), None, 0):
            return None
        mask, _hybrid = parse_pcore_mask(buf.raw)
        return mask
    except Exception:
        return None


def boost_game_process(pid: int) -> dict[str, Any]:
    """Приоритет HIGH + привязка к производительным ядрам (Windows).

    Возвращает отчёт: {"priority": bool, "cores": "8 P-ядер" | ""}.
    """
    report: dict[str, Any] = {"priority": False, "cores": ""}
    if sys.platform != "win32" or pid <= 0:
        return report
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    PROCESS_SET_INFORMATION = 0x0200
    PROCESS_QUERY_INFORMATION = 0x0400
    handle = kernel32.OpenProcess(
        PROCESS_SET_INFORMATION | PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        return report
    try:
        if kernel32.SetPriorityClass(handle, HIGH_PRIORITY_CLASS):
            report["priority"] = True
        mask = _performance_cpu_mask()
        if mask:
            # ctypes сам приведёт c_size_t к DWORD_PTR (не к 32-бит int).
            if kernel32.SetProcessAffinityMask(handle, ctypes.c_size_t(mask)):
                report["cores"] = f"{bin(mask).count('1')} P-ядер"
    except Exception:
        pass
    finally:
        kernel32.CloseHandle(handle)
    return report


def _pids_for_names(names: set[str]) -> list[int]:
    """PID процессов по именам (tasklist), Windows."""
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pids: list[int] = []
    for line in out.splitlines():
        parts = line.split('","')
        if len(parts) >= 2:
            name = parts[0].strip('"').lower()
            if name in names:
                try:
                    pids.append(int(parts[1].strip('"')))
                except ValueError:
                    continue
    return pids


def boost_running_game(timeout: float = 6.0) -> dict[str, Any]:
    """Ждёт появления gta_sa.exe (или samp.exe) и применяет CPU-буст.

    Основной рендер-процесс — gta_sa.exe; samp.exe поднимается первым,
    поэтому ждём до `timeout` секунд в фоновом потоке лаунчера.
    """
    report: dict[str, Any] = {"priority": False, "cores": "", "pid": 0}
    if sys.platform != "win32":
        return report
    deadline = time.monotonic() + timeout
    while True:
        gta_pids = _pids_for_names({GAME_EXE})
        target = gta_pids[0] if gta_pids else (
            (_pids_for_names({SAMP_EXE}) or [0])[0])
        if target:
            report = boost_game_process(target)
            report["pid"] = target
            if report["priority"] or report["cores"]:
                return report
        if time.monotonic() >= deadline:
            return report
        time.sleep(0.4)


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
