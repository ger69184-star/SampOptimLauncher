"""Главное окно лаунчера: вкладки, статус, запуск игры, скрытие/показ."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import __version__
from .catalog import Catalog
from .config import ConfigStore
from .game import (
    GameWatcher,
    boost_running_game,
    launch_game,
    pop_show_request,
    request_show,
    restore_power_plan,
    set_idle_priority,
    switch_to_performance_power_plan,
    validate_nickname,
)
from .query import ServerInfo
from .recorder import ScreenRecorder
from .ui.runner import JobRunner
from .ui.theme import ACCENT, BG_ALT, apply_theme
from .ui.theme import BG as BG_COLOR
from .ui.theme import ENTRY_BG as ENTRY_COLOR
from .ui.theme import FG as FG_COLOR

SHOW_TICK_MS = 1000
MEMORY_TICK_MS = 5000


class TkDialogs:
    """Реальные диалоги Tk (подменяются в тестах)."""

    def __init__(self, tk: Any) -> None:
        self._tk = tk

    def ask_string(self, title: str, prompt: str, initialvalue: str = "") -> str | None:
        from tkinter import simpledialog
        return simpledialog.askstring(title, prompt, initialvalue=initialvalue,
                                      parent=None)

    def ask_yes_no(self, title: str, message: str) -> bool:
        from tkinter import messagebox
        return bool(messagebox.askyesno(title, message))

    def show_error(self, title: str, message: str) -> None:
        from tkinter import messagebox
        messagebox.showerror(title, message)

    def show_info(self, title: str, message: str) -> None:
        from tkinter import messagebox
        messagebox.showinfo(title, message)

    def ask_directory(self, title: str) -> str | None:
        from tkinter import filedialog
        return filedialog.askdirectory(title=title) or None

    def ask_text(self, title: str, prompt: str, initial: str = "") -> str | None:
        """Многострочный ввод (модальный)."""
        import tkinter as tk

        win = tk.Toplevel()
        win.title(title)
        win.geometry("520x360")
        win.configure(bg=BG_COLOR)
        tk.Label(win, text=prompt, wraplength=500, justify="left",
                 bg=BG_COLOR, fg=FG_COLOR, font=("Segoe UI", 10)).pack(
            padx=12, pady=(12, 6), anchor="w")
        text = tk.Text(win, width=64, height=14, bg=ENTRY_COLOR, fg=FG_COLOR,
                       insertbackground=FG_COLOR, relief="flat",
                       font=("Consolas", 10))
        text.pack(padx=12, pady=4, fill="both", expand=True)
        if initial:
            text.insert("1.0", initial)
        result: dict[str, str | None] = {"value": None}

        def ok() -> None:
            result["value"] = text.get("1.0", "end-1c")
            win.destroy()

        bar = tk.Frame(win, bg=BG_COLOR)
        bar.pack(fill="x", padx=12, pady=10)
        tk.Button(bar, text="Отмена", command=win.destroy, width=10,
                  bg=BG_ALT, fg=FG_COLOR, relief="flat").pack(side="right", padx=(6, 0))
        tk.Button(bar, text="ОК", command=ok, width=10, bg=ACCENT, fg="#ffffff",
                  relief="flat").pack(side="right")
        win.grab_set()
        win.wait_window()
        return result["value"]

    def ask_open_file(self, title: str,
                      filetypes: list[tuple[str, str]] | None = None) -> str | None:
        from tkinter import filedialog
        chosen = filedialog.askopenfilename(
            title=title,
            filetypes=filetypes or [("Все файлы", "*.*")],
        )
        return chosen or None

    def ask_save_file(self, title: str, defaultextension: str = ".json",
                      initialfile: str = "") -> str | None:
        from tkinter import filedialog
        chosen = filedialog.asksaveasfilename(
            title=title,
            defaultextension=defaultextension,
            initialfile=initialfile,
            filetypes=[("JSON", "*.json"), ("Все файлы", "*.*")],
        )
        return chosen or None


class LauncherApp:
    """Сборка интерфейса и вся коммуникация между вкладками."""

    def __init__(
        self,
        root: Any,
        tk: Any,
        ttk: Any,
        store: ConfigStore,
        catalog: Catalog,
        dialogs: Any | None = None,
    ) -> None:
        self.root = root
        self.tk = tk
        self.ttk = ttk
        self.store = store
        self.catalog = catalog
        self.dialogs = dialogs or TkDialogs(tk)
        self.runner = JobRunner(root)
        self.mods_tab: Any = None
        self.servers_tab: Any = None
        self.optimize_tab: Any = None
        self.settings_tab: Any = None
        self._game_watcher: GameWatcher | None = None
        self._game_seen = False
        self._auto_refresh_job: str | None = None
        self._closing = False
        self.custom_tab: Any = None
        self.recorder = ScreenRecorder()

        self._build_ui()
        self._start_timers()
        # Глобальный F9: старт/стоп записи экрана прямо в игре (Windows).
        self.recorder.start_hotkey(self._on_record_hotkey)
        self.set_status("Готово. Выберите сервер или настройте оптимизацию.")

    # ------------------------------------------------------------- сборка UI

    def _build_ui(self) -> None:
        _tk, ttk = self.tk, self.ttk

        header = ttk.Frame(self.root, style="Header.TFrame")
        header.pack(fill="x")
        ttk.Label(header, text="SampOptim", style="Title.TLabel").pack(
            side="left", padx=(14, 6), pady=9)
        ttk.Label(header, text=f"v{__version__} · SA-MP лаунчер",
                  style="Subtitle.TLabel").pack(side="left", pady=12)
        self.mem_label = ttk.Label(header, text="", style="Subtitle.TLabel")
        self.mem_label.pack(side="right", padx=14)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        servers_frame = ttk.Frame(self.notebook)
        mods_frame = ttk.Frame(self.notebook)
        optimize_frame = ttk.Frame(self.notebook)
        custom_frame = ttk.Frame(self.notebook)
        settings_frame = ttk.Frame(self.notebook)
        self.notebook.add(servers_frame, text="  Серверы  ")
        self.notebook.add(mods_frame, text="  Моды  ")
        self.notebook.add(optimize_frame, text="  Оптимизация  ")
        self.notebook.add(custom_frame, text="  Кастомизация  ")
        self.notebook.add(settings_frame, text="  Настройки  ")

        # Вкладки импортируем здесь, чтобы тесты могли подменить tkinter.
        from .ui.custom_tab import CustomTab
        from .ui.mods_tab import ModsTab
        from .ui.optimize_tab import OptimizeTab
        from .ui.servers_tab import ServersTab
        from .ui.settings_tab import SettingsTab

        self.servers_tab = ServersTab(self, servers_frame)
        self.mods_tab = ModsTab(self, mods_frame)
        self.optimize_tab = OptimizeTab(self, optimize_frame)
        self.custom_tab = CustomTab(self, custom_frame)
        self.settings_tab = SettingsTab(self, settings_frame)

        status_bar = ttk.Frame(self.root, style="Header.TFrame")
        status_bar.pack(fill="x", side="bottom")
        self.status_label = ttk.Label(status_bar, text="", anchor="w",
                                      style="Subtitle.TLabel")
        self.status_label.pack(fill="x", padx=12, pady=5)

        try:
            self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        except Exception:
            pass

    # --------------------------------------------------------------- таймеры

    def _start_timers(self) -> None:
        self._after(SHOW_TICK_MS, self._tick_show_request)
        self._after(MEMORY_TICK_MS, self._tick_memory)

    def _after(self, ms: int, callback: Callable[[], None]) -> str | None:
        try:
            return str(self.root.after(ms, callback))
        except Exception:
            return None

    def _tick_show_request(self) -> None:
        if self._closing:
            return
        if pop_show_request():
            self.show_window("Запрошен показ окна (второй запуск лаунчера)")
        self._after(SHOW_TICK_MS, self._tick_show_request)

    def _tick_memory(self) -> None:
        if self._closing:
            return
        from .game import current_memory_mb
        mb = current_memory_mb()
        if mb:
            try:
                self.mem_label.configure(text=f"Память лаунчера: {mb:.0f} МБ")
            except Exception:
                pass
        self._after(MEMORY_TICK_MS, self._tick_memory)

    def schedule_auto_refresh(self) -> None:
        """Ставит единственный таймер авто-обновления (предыдущий отменяется).

        Вызывается из настроек и по завершении каждой загрузки списка —
        без отмены каждый вызов плодил новую цепочку ``after``, и
        обновления шли в несколько раз чаще заданного интервала.
        """
        if self._auto_refresh_job:
            try:
                self.root.after_cancel(self._auto_refresh_job)
            except Exception:
                pass
            self._auto_refresh_job = None
        settings = self.store.settings
        if not settings.auto_refresh_servers:
            return
        delay = max(15, int(settings.refresh_interval)) * 1000

        def tick() -> None:
            self._auto_refresh_job = None
            if self._closing or not self.store.settings.auto_refresh_servers:
                return
            if self.is_visible() and self.servers_tab is not None:
                if self.servers_tab.src_var.get() == "internet" and not self.servers_tab._refreshing:
                    self.servers_tab.refresh()
            self.schedule_auto_refresh()

        self._auto_refresh_job = self._after(delay, tick)

    # -------------------------------------------------------- служебные API

    def set_status(self, text: str) -> None:
        try:
            self.status_label.configure(text=text)
        except Exception:
            pass

    def is_visible(self) -> bool:
        try:
            return self.root.state() != "withdrawn"
        except Exception:
            return True

    def show_window(self, message: str = "") -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass
        set_idle_priority(False)
        if message:
            self.set_status(message)

    def hide_window(self) -> None:
        try:
            self.root.withdraw()
        except Exception:
            pass

    def game_dir(self) -> Path | None:
        raw = (self.store.settings.game_dir or "").strip()
        if not raw:
            return None
        from .paths import is_game_dir
        path = Path(raw)
        if is_game_dir(path):
            return path
        return None

    def on_settings_saved(self) -> None:
        if self.mods_tab is not None:
            self.mods_tab.refresh_components()
        if self.store.settings.auto_refresh_servers:
            self.schedule_auto_refresh()

    def refresh_mods_status(self) -> None:
        if self.mods_tab is not None:
            self.mods_tab.refresh_components()
        if self.optimize_tab is not None:
            self.optimize_tab.status.configure(
                text=self.optimize_tab.status_from_disk())

    # -------------------------------------------------------------- диалоги

    def ask_string(self, title: str, prompt: str, initialvalue: str = "") -> str | None:
        return self.dialogs.ask_string(title, prompt, initialvalue)

    def ask_yes_no(self, title: str, message: str) -> bool:
        return bool(self.dialogs.ask_yes_no(title, message))

    def show_error(self, title: str, message: str) -> None:
        self.dialogs.show_error(title, message)

    def show_info(self, title: str, message: str) -> None:
        self.dialogs.show_info(title, message)

    def save_settings(self) -> bool:
        """Сохранение настроек с видимой ошибкой.

        Без этого сбой записи (нет прав на папку данных и т.п.) теряется
        молча: изменение выглядит применённым, но после перезапуска
        лаунчера исчезает — «серверы не сохранились».
        """
        try:
            self.store.save()
            return True
        except Exception as exc:
            self.show_error(
                "Сохранение настроек",
                f"Не удалось записать настройки:\n{exc}\n\n"
                "Изменения НЕ сохранены — после перезапуска лаунчера "
                "они потеряются. Проверьте доступ к папке данных лаунчера.",
            )
            return False

    def ask_directory(self, title: str) -> str | None:
        return self.dialogs.ask_directory(title)

    def ask_text(self, title: str, prompt: str, initial: str = "") -> str | None:
        return self.dialogs.ask_text(title, prompt, initial)

    def ask_open_file(self, title: str,
                      filetypes: list[tuple[str, str]] | None = None) -> str | None:
        return self.dialogs.ask_open_file(title, filetypes)

    def ask_save_file(self, title: str, defaultextension: str = ".json",
                      initialfile: str = "") -> str | None:
        return self.dialogs.ask_save_file(title, defaultextension, initialfile)

    def open_path(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(path))  # noqa: S606
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", str(path)])
            else:
                import subprocess
                subprocess.Popen(["xdg-open", str(path)])
        except OSError:
            self.set_status(f"Не удалось открыть: {path}")

    # -------------------------------------------------------- подключение

    def connect_to_server(self, info: ServerInfo, password: str | None = None) -> None:
        game_dir = self.game_dir()
        if game_dir is None:
            self.set_status("Сначала укажите путь к GTA SA в настройках")
            if self.notebook is not None:
                try:
                    self.notebook.select(4)  # вкладка «Настройки»
                except Exception:
                    pass
            return

        # Ник проверяем ДО запуска: сервер отклоняет его сразу же
        # (CONNECTION REJECTED: Unacceptable NickName) — лучше сказать
        # об этом в лаунчере, чем молча уходить в «чёрный экран» игры.
        settings = self.store.settings
        nick_err = validate_nickname(settings.nickname)
        if nick_err:
            self.show_error(
                "Недопустимый ник",
                f"Ник «{settings.nickname}»: {nick_err}.\n"
                "Серверы SA-MP принимают только латиницу и цифры "
                "(3–20 символов). Исправьте ник в настройках "
                "(вкладка «Настройки»).",
            )
            return

        # Подсказки о несогласованных модах: например, SAMPFUNCS без CLEO
        # молча не загрузится — игрок не увидит заставку и решит, что
        # «мод не работает». Запуск не блокируем, но говорим явно.
        hints: list[str] = []
        try:
            from .installer import consistency_warnings
            hints.extend(consistency_warnings(game_dir, self.catalog))
        except Exception:
            pass
        if settings.optimize.fps_overlay:
            from .paths import optimizer_script_path
            if not optimizer_script_path(game_dir).is_file():
                hints.append(
                    "Включён оверлей FPS, но скрипт sampoptim.lua не "
                    "установлен: вкладка «Оптимизация» → «Установить скрипт»."
                )
        if hints:
            self.show_info("Проверка перед запуском", "\n".join(hints))

        if info.password and password is None:
            password = self.ask_string(
                "Сервер с паролем",
                f"Введите пароль для {info.hostname or info.address}:",
            )
            if password is None:
                return

        # Сохраняем историю и «недавние».
        settings = self.store.settings
        settings.history = _add_history(settings.history, info)
        settings.last_servers = _add_history(settings.last_servers, info, limit=20)
        self.save_settings()
        if self.servers_tab is not None:
            self.servers_tab.update_quick_links()

        # Короткий UDP-запрос ДО запуска игры: если сервер мёртв, игрок
        # уходит в бесконечные «The server didn't respond» — лучше спросить
        # здесь, в лаунчере.
        self.set_status(f"Проверяю сервер {info.hostname or info.address}…")

        def probe() -> bool:
            return self._server_alive(info)

        def probe_done(alive: bool) -> None:
            if not alive:
                if not self.ask_yes_no(
                    "Сервер не отвечает",
                    f"{info.hostname or info.address}:{info.port} не ответил "
                    "на запрос — возможно, сервер офлайн или недоступен "
                    "из вашей сети.\n\nВсё равно запустить игру?",
                ):
                    self.set_status("Запуск отменён — сервер не отвечает")
                    return
            self._launch_connect(info, password)

        self.runner.submit(
            probe, on_done=probe_done,
            on_error=lambda _e: self._launch_connect(info, password),
            name="probe",
        )

    def _server_alive(self, info: ServerInfo) -> bool:
        """Быстрый UDP-запрос SA-MP: отвечает ли сервер прямо сейчас."""
        from .query import SampQuerier
        try:
            SampQuerier(timeout=2.0).ping(info.ip, info.port)
            return True
        except Exception:
            return False

    def _launch_connect(self, info: ServerInfo, password: str | None) -> None:
        """Запуск игры на сервер (после проверки, что сервер отвечает)."""
        game_dir = self.game_dir()
        if game_dir is None:
            self.set_status("Путь к игре не задан")
            return
        settings = self.store.settings
        # Окно НЕ скрываем заранее: прячем только когда игра реально
        # появилась — иначе при неудачном запуске пользователь видит
        # «проваленный» исчезнувший лаунчер без каких-либо объяснений.
        self.set_status(f"Запуск: {info.hostname or info.address}…")

        def work() -> Any:
            return launch_game(game_dir, info, settings.nickname, password or "")

        def done(_proc: Any) -> None:
            self.set_status("Запускаю игру…")
            self._start_watcher()

        def error(exc: BaseException) -> None:
            self.set_status(f"Не удалось запустить: {exc}")
            self.show_error("Ошибка запуска", str(exc))

        self.runner.submit(work, on_done=done, on_error=error, name="launch")

    def _start_watcher(self) -> None:
        if self._game_watcher is not None:
            self._game_watcher.stop()
        # Новый цикл наблюдения — старый статус «игра видена» не врёт:
        # иначе после незакрытого ватчера неудачный запуск показал бы
        # ложное «Игра закрыта» вместо диагностики.
        self._game_seen = False

        def on_exited() -> None:
            # Колбэк из фонового потока — возвращаем в Tk.
            self.runner.post(self._on_game_exited)

        self._game_watcher = GameWatcher(
            on_exited, on_game_appeared=self._on_game_appeared)
        self._game_watcher.start()

    def _on_game_appeared(self) -> None:
        """Из потока наблюдателя: игра появилась → скрыть окно и буст."""
        self._game_seen = True
        self.runner.post(self._on_game_appeared_ui)
        if not self.store.settings.optimize.cpu_boost:
            return
        report = boost_running_game()
        switch_to_performance_power_plan()
        if report.get("priority") or report.get("cores"):
            cores = report.get("cores") or ""
            text = "CPU-буст: приоритет HIGH"
            if cores:
                text += f", {cores}"
            text += ", схема питания на максимум"
            self.runner.post(self.set_status, text)

    def _on_game_appeared_ui(self) -> None:
        """Скрытие окна — только когда игра действительно запущена."""
        if self.store.settings.hide_on_game_start:
            self.hide_window()
            if self.store.settings.low_priority_when_idle:
                set_idle_priority(True)
            self.set_status(
                "Игра запущена — лаунчер скрыт, вернётся после выхода из игры.")
        else:
            self.set_status("Игра запущена")

    def _on_game_exited(self) -> None:
        self._game_watcher = None
        seen = self._game_seen
        self._game_seen = False
        restore_power_plan()  # вернуть схему питания, как была
        set_idle_priority(False)
        if not seen:
            # Игра так и не появилась (или крашнулась быстрее опроса).
            self.show_window(
                "Игра не запустилась — проверьте путь к GTA SA, версию "
                "игры (нужна 1.0 US/EU) и антивирус.")
        elif self.store.settings.hide_on_game_start:
            self.show_window("Игра закрыта — лаунчер снова виден")
        else:
            self.set_status("Игра закрыта")

    # ------------------------------------------------------------ запись экрана

    def _on_record_hotkey(self) -> None:
        """F9 из потока хоткея → в главный поток Tk."""
        self.runner.post(self._toggle_recording)

    def _toggle_recording(self) -> None:
        settings = self.store.settings
        if self.recorder.is_recording:
            path = self.recorder.stop()
            if path:
                self.set_status(f"⏹ Запись сохранена: {path.name}")
            else:
                self.set_status("⏹ Запись остановлена")
            return
        err = self.recorder.start(settings.rec_fps, settings.rec_quality)
        if err:
            self.set_status(err)
            return
        self.set_status(
            f"⏺ Запись экрана: {settings.rec_fps} FPS — F9 или кнопка «Стоп»")

    def launch_singleplayer(self) -> None:
        """Запуск GTA без сервера (для отладки)."""
        game_dir = self.game_dir()
        if game_dir is None:
            self.set_status("Путь к игре не задан")
            return
        settings = self.store.settings

        def work() -> Any:
            return launch_game(game_dir, None, settings.nickname)

        def done(_proc: Any) -> None:
            self.set_status("Запускаю игру…")
            self._start_watcher()

        def error(exc: BaseException) -> None:
            self.set_status(f"Ошибка: {exc}")

        self.runner.submit(work, on_done=done, on_error=error, name="launch-sp")

    # ------------------------------------------------------------ закрытие

    def on_close(self) -> None:
        self.quit_after_uninstall()

    def quit_after_uninstall(self) -> None:
        self._closing = True
        try:
            self.recorder.shutdown()
        except Exception:
            pass
        restore_power_plan()
        try:
            self.runner.shutdown()
            if self._game_watcher is not None:
                self._game_watcher.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def pump_for_tests(self) -> int:
        """Только для тестов: разбор очереди колбэков."""
        return self.runner.pump()


def _add_history(history: list[dict], info: ServerInfo, limit: int = 50) -> list[dict]:
    data = info.to_dict()
    key = info.key
    result = [h for h in history
              if f"{h.get('ip', '')}:{h.get('port', 7777)}".lower() != key]
    result.insert(0, data)
    return result[:limit]


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------

def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
    except Exception:
        return False


def _acquire_single_instance() -> bool:
    """True — можно продолжать; False — другой экземпляр уже работает."""
    from .paths import data_dir
    lock = data_dir() / "instance.lock"
    try:
        old_pid = int(lock.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        old_pid = 0
    if old_pid and old_pid != os.getpid() and _pid_alive(old_pid):
        request_show()
        return False
    try:
        lock.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    return True


def _run_cli_uninstall() -> int:
    """Режим ``--uninstall``: удалить моды, данные и сам лаунчер (CLI)."""
    from .catalog import Catalog, CatalogError
    from .paths import find_game_dir
    from .uninstaller import start_full_uninstall

    try:
        catalog = Catalog.load()
    except (CatalogError, OSError):
        catalog = Catalog.from_dict({})
    # --from-uninstaller: нас запустил unins000.exe — файлы удалит он сам.
    error = start_full_uninstall(
        find_game_dir(),
        catalog,
        remove_files="--from-uninstaller" not in sys.argv[1:],
    )
    if error:
        print(error, file=sys.stderr)
        return 1
    return 0


def main() -> int:
    """Инициализация и запуск главного цикла Tk."""
    if "--uninstall" in sys.argv[1:]:
        return _run_cli_uninstall()
    if not _acquire_single_instance():
        return 0

    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError:
        print("Для запуска лаунчера нужен Python с tkinter.", file=sys.stderr)
        return 1

    from .paths import config_path  # noqa: F401  (проверка доступности данных)

    root = tk.Tk()
    root.title("SampOptimLauncher — SA-MP")
    root.geometry("1060x700")
    root.minsize(880, 580)
    root.configure(bg="#171a21")

    # Иконка окна (resources/icon.ico; есть не всегда — не критично).
    try:
        from .paths import app_dir as _app_dir
        icon = _app_dir() / "resources" / "icon.ico"
        if not icon.is_file():
            icon = Path(__file__).resolve().parent.parent / "resources" / "icon.ico"
        if icon.is_file():
            root.iconbitmap(str(icon))
    except Exception:
        pass

    style = ttk.Style(root)
    apply_theme(style)

    store = ConfigStore()
    try:
        catalog = Catalog.load()
    except Exception as exc:  # noqa: BLE001
        from tkinter import messagebox
        messagebox.showerror("Каталог", f"Не удалось загрузить каталог модов:\n{exc}")
        return 1

    app = LauncherApp(root, tk, ttk, store, catalog)

    # Первая закачка списка — сразу после старта (если включено).
    if store.settings.auto_refresh_servers:
        app.servers_tab.refresh()

    # Регистрация в списке установленных программ (для установленной копии).
    from .uninstaller import install_uninstall_entry
    install_uninstall_entry()

    # Низкий приоритет в фоне, если включено.
    if store.settings.low_priority_when_idle:
        set_idle_priority(True)

    root.mainloop()

    # Убираем запись экземпляра.
    try:
        from .paths import data_dir
        (data_dir() / "instance.lock").unlink(missing_ok=True)
    except OSError:
        pass
    return 0
