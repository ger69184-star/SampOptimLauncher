"""Вкладка «Настройки»: путь к игре, ник, поведение, удаление."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..game import validate_nickname
from ..paths import GTA_EXE, SAMP_EXE, data_dir, find_game_dir

if TYPE_CHECKING:
    from ..app import LauncherApp


class SettingsTab:
    def __init__(self, app: LauncherApp, parent: Any) -> None:
        self.app = app
        self.frame = parent
        self._build()
        self.load_from_settings()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        tk = self.app.tk
        ttk = self.app.ttk

        box = ttk.Frame(self.frame)
        box.pack(fill="x", padx=14, pady=12)

        # Путь к игре
        row = ttk.Frame(box)
        row.pack(fill="x", pady=6)
        ttk.Label(row, text="Каталог GTA SA + SA-MP:", width=26, anchor="w").pack(side="left")
        self.game_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.game_var, width=52).pack(side="left", padx=6)
        ttk.Button(row, text="Обзор…", command=self.browse_game).pack(side="left")
        ttk.Button(row, text="Автопоиск", command=self.autodetect_game).pack(side="left", padx=4)
        self.game_status = ttk.Label(box, text="", style="Dim.TLabel")
        self.game_status.pack(anchor="w")

        gta_row = ttk.Frame(box)
        gta_row.pack(fill="x", pady=(2, 4))
        ttk.Button(gta_row, text="Установить GTA SA из папки…",
                   command=self.import_gta_from_folder).pack(side="left")
        ttk.Label(
            gta_row,
            text="GTA SA не входит в лаунчер: купите игру (Steam / Rockstar) "
                 "или скопируйте свою копию из уже установленной папки",
            style="Dim.TLabel", wraplength=480,
        ).pack(side="left", padx=10)

        # Ник
        row = ttk.Frame(box)
        row.pack(fill="x", pady=6)
        ttk.Label(row, text="Ник в игре:", width=26, anchor="w").pack(side="left")
        self.nick_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.nick_var, width=24).pack(side="left", padx=6)
        ttk.Label(row, text="передаётся в samp.exe как -n",
                  style="Dim.TLabel").pack(side="left")

        # Поведение
        group = ttk.Labelframe(box, text="Поведение лаунчера")
        group.pack(fill="x", pady=(10, 4))
        self.hide_var = tk.BooleanVar(value=True)
        self.autorefresh_var = tk.BooleanVar(value=True)
        self.lowpri_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            group, text="Прятать лаунчер при запуске игры и показывать после выхода",
            variable=self.hide_var,
        ).pack(anchor="w", padx=10, pady=3)
        ttk.Checkbutton(
            group, text="Автоматически обновлять список серверов",
            variable=self.autorefresh_var,
        ).pack(anchor="w", padx=10, pady=3)
        ttk.Checkbutton(
            group, text="Низкий приоритет процесса в фоне (меньше грузит ПК)",
            variable=self.lowpri_var,
        ).pack(anchor="w", padx=10, pady=3)

        row = ttk.Frame(box)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="Обновлять список каждые (сек):", width=26,
                  anchor="w").pack(side="left")
        self.interval_var = tk.IntVar(value=60)
        self.rec_fps_var = tk.StringVar(value="30")
        self.rec_quality_var = tk.StringVar(value="90")
        spin = ttk.Spinbox(row, from_=15, to=3600, textvariable=self.interval_var,
                           width=8)
        spin.pack(side="left", padx=6)

        # Данные и удаление
        group2 = ttk.Labelframe(box, text="Данные и удаление")
        group2.pack(fill="x", pady=(10, 4))
        btns = ttk.Frame(group2)
        btns.pack(fill="x", padx=10, pady=6)
        ttk.Button(btns, text="Открыть папку данных",
                   command=self.open_data_dir).pack(side="left")
        ttk.Button(btns, text="Очистить кэш серверов",
                   command=self.clear_cache).pack(side="left", padx=8)
        ttk.Button(btns, text="Удалить моды из игры",
                   command=self.uninstall_mods).pack(side="left", padx=8)
        ttk.Button(btns, text="Полное удаление лаунчера",
                   style="Danger.TButton",
                   command=self.full_uninstall).pack(side="right")
        ttk.Label(
            group2,
            text="«Полное удаление» сначала убирает установленные моды и данные, "
                 "затем удаляет саму программу при выходе.",
            style="Dim.TLabel", wraplength=560,
        ).pack(anchor="w", padx=10, pady=(0, 8))

        # Запись экрана (встроенная, AVI/MJPG).
        rec = ttk.Labelframe(
            box, text="Запись экрана игры (встроенная, AVI — без сторонних программ)")
        rec.pack(fill="x", pady=(10, 0), padx=10)

        rec_row = ttk.Frame(rec)
        rec_row.pack(fill="x", padx=10, pady=(6, 2))
        ttk.Label(rec_row, text="Частота:").pack(side="left")
        ttk.Combobox(rec_row, textvariable=self.rec_fps_var, width=5,
                     state="readonly", values=("15", "24", "30", "60")).pack(
            side="left", padx=(4, 14))
        ttk.Label(rec_row, text="Качество:").pack(side="left")
        ttk.Combobox(rec_row, textvariable=self.rec_quality_var, width=5,
                     state="readonly",
                     values=("60", "70", "80", "90", "95")).pack(
            side="left", padx=4)
        ttk.Label(rec_row, text="(JPEG, выше — толще файл)",
                  style="Dim.TLabel").pack(side="left", padx=6)

        rec_btns = ttk.Frame(rec)
        rec_btns.pack(fill="x", padx=10, pady=2)
        ttk.Button(rec_btns, text="⏺ Запись / ⏹ Стоп (F9)",
                   command=self.toggle_record).pack(side="left")
        ttk.Button(rec_btns, text="Открыть папку записей",
                   command=self.open_videos_dir).pack(side="left", padx=6)
        self.rec_state = ttk.Label(rec_btns, text="", style="Dim.TLabel")
        self.rec_state.pack(side="left", padx=8)
        ttk.Label(
            rec,
            text="Пишется окно игры в фоне (GDI → AVI/MJPEG): работает F9 "
                 "прямо в игре, запись стартует с первым кадром. Файл "
                 "открывается любым плеером; при закрытии игры запись "
                 "останавливается автоматически.",
            style="Dim.TLabel", wraplength=560,
        ).pack(anchor="w", padx=10, pady=(2, 8))

        # О приложении
        ttk.Label(
            box,
            text="SampOptimLauncher — браузер серверов, менеджер модов "
                 "(MoonLoader, CLEO, фиксы) и гибкая оптимизация GTA SA. "
                 "Не связан с Rockstar Games и SA-MP.",
            style="Dim.TLabel", wraplength=560,
        ).pack(anchor="w", pady=(12, 0))

        save_row = ttk.Frame(box)
        save_row.pack(fill="x", pady=(14, 0))
        ttk.Button(save_row, text="💾 Сохранить настройки", style="Accent.TButton",
                   command=self.save).pack(side="left")
        ttk.Button(save_row, text="⬆ Экспорт…",
                   command=self.export_settings).pack(side="left", padx=(12, 0))
        ttk.Button(save_row, text="⬇ Импорт…",
                   command=self.import_settings).pack(side="left", padx=6)
        self.status = ttk.Label(save_row, text="", style="Dim.TLabel")
        self.status.pack(side="left", padx=10)

    # ------------------------------------------------------------ состояние

    def load_from_settings(self) -> None:
        s = self.app.store.settings
        self.game_var.set(s.game_dir)
        self.nick_var.set(s.nickname)
        self.hide_var.set(bool(s.hide_on_game_start))
        self.autorefresh_var.set(bool(s.auto_refresh_servers))
        self.lowpri_var.set(bool(s.low_priority_when_idle))
        self.interval_var.set(int(s.refresh_interval))
        self.rec_fps_var.set(str(s.rec_fps))
        self.rec_quality_var.set(str(s.rec_quality))
        self._update_rec_state()
        self._update_game_status()

    def _update_game_status(self) -> None:
        path = self.game_var.get().strip()
        if not path:
            self.game_status.configure(text="Путь не задан — нажмите «Автопоиск»")
            return
        p = Path(path)
        gta = (p / GTA_EXE).is_file()
        samp = (p / SAMP_EXE).is_file()
        if gta and samp:
            text = "✓ Каталог корректен (gta_sa.exe + samp.exe найдены)"
        elif gta:
            text = "⚠ GTA найдена, но SA-MP не установлен (нет samp.exe)"
        else:
            text = "✗ В каталоге нет gta_sa.exe"
        self.game_status.configure(text=text)

    def browse_game(self) -> None:
        directory = self.app.ask_directory("Выберите каталог GTA San Andreas")
        if directory:
            self.game_var.set(directory)
            self._update_game_status()

    # --------------------------------------------------- установка GTA SA

    def import_gta_from_folder(self) -> None:
        """Копирует GTA SA из существующей папки и ставит путь к игре.

        Лаунчер не распространяет игру: переносится копия, которая уже
        есть у пользователя (флешка, старая установка, другой диск).
        """
        src = self.app.ask_directory(
            "Папка, в которой уже есть GTA San Andreas (gta_sa.exe)")
        if not src:
            return
        src_p = Path(src)
        if not (src_p / GTA_EXE).is_file():
            self.app.show_error(
                "Установка GTA SA",
                f"В папке нет {GTA_EXE}:\n{src}\n\nВыберите папку с игрой.")
            return
        dst = self.app.ask_directory(
            "Куда скопировать игру (новая пустая папка)")
        if not dst:
            return
        dst_p = Path(dst)
        try:
            same = src_p.resolve() == dst_p.resolve()
        except OSError:
            same = False
        if same:
            self._set_game_path(dst_p)   # уже установлено — просто путь
            return
        try:
            inside = dst_p.resolve().is_relative_to(src_p.resolve())
        except OSError:
            inside = False
        if inside:
            self.app.show_error(
                "Установка GTA SA",
                "Целевая папка находится ВНУТРИ исходной — так копировать "
                "нельзя (получится бесконечное вложение).\n"
                "Выберите отдельную папку, лучше на другом диске.")
            return
        if (dst_p / GTA_EXE).is_file():
            self._set_game_path(dst_p)   # там уже есть игра — просто путь
            return
        if dst_p.exists():
            try:
                not_empty = any(dst_p.iterdir())
            except OSError:
                not_empty = True
            if not_empty:
                self.app.show_error(
                    "Установка GTA SA",
                    "Целевая папка не пуста.\nСоздайте новую пустую папку.")
                return

        self.status.configure(text="Копирование игры…")
        self.app.set_status("Копирование GTA SA — может занять несколько минут")

        def work() -> str:
            import shutil
            shutil.copytree(src_p, dst_p, dirs_exist_ok=True)
            return str(dst_p)

        def done(path_str: str) -> None:
            self._set_game_path(Path(path_str))
            if (Path(path_str) / SAMP_EXE).is_file():
                self.status.configure(text="✓ GTA SA скопирована, путь установлен")
                self.app.set_status("GTA SA установлена — путь к игре сохранён")
            else:
                self.status.configure(text="✓ Путь установлен, но нет samp.exe")
                self.app.set_status(
                    "GTA SA скопирована, но SA-MP не найден — переустановите "
                    "лаунчер с выбором этой папки")

        def error(exc: BaseException) -> None:
            self.status.configure(text=f"Ошибка: {exc}")
            self.app.show_error("Установка GTA SA", str(exc))

        self.app.runner.submit(work, on_done=done, on_error=error,
                               name="gta-import")

    def _set_game_path(self, path: Path) -> None:
        s = self.app.store.settings
        s.game_dir = str(path)
        self.app.save_settings()
        self.load_from_settings()
        self.app.on_settings_saved()

    def autodetect_game(self) -> None:
        found = find_game_dir()
        if found:
            self.game_var.set(str(found))
            self._update_game_status()
            self.status.configure(text="Игра найдена автоматически")
        else:
            self.status.configure(text="Автопоиск не нашёл игру — укажите вручную")
        self._update_game_status()

    def save(self) -> None:
        nick = self.nick_var.get().strip() or "Player"
        nick_err = validate_nickname(nick)
        if nick_err:
            self.app.show_error(
                "Недопустимый ник",
                f"Ник «{nick}»: {nick_err}.\n"
                "Серверы SA-MP принимают только латиницу, цифры и "
                "знаки _ [ ] . - (3–20 символов). Исправьте ник "
                "и сохраните настройки снова.",
            )
            return
        s = self.app.store.settings
        s.game_dir = self.game_var.get().strip()
        s.nickname = nick
        s.hide_on_game_start = bool(self.hide_var.get())
        s.auto_refresh_servers = bool(self.autorefresh_var.get())
        s.low_priority_when_idle = bool(self.lowpri_var.get())
        try:
            s.refresh_interval = int(self.interval_var.get())
        except Exception:
            s.refresh_interval = 60
        try:
            s.rec_fps = int(self.rec_fps_var.get())
        except Exception:
            s.rec_fps = 30
        try:
            s.rec_quality = int(self.rec_quality_var.get())
        except Exception:
            s.rec_quality = 90
        self.app.save_settings()
        self.status.configure(text="✓ Сохранено")
        self.app.set_status("Настройки сохранены")
        self._update_game_status()
        self.app.on_settings_saved()

    # ------------------------------------------------------------- действия

    def export_settings(self) -> None:
        """Сохраняет все настройки (включая избранное) в JSON-файл."""
        path = self.app.ask_save_file("Экспорт настроек", ".json",
                                      "sampoptim_settings.json")
        if not path:
            return
        try:
            payload = json.dumps(self.app.store.settings.as_dict(),
                                 ensure_ascii=False, indent=2)
            Path(path).write_text(payload, encoding="utf-8")
        except OSError as exc:
            self.app.show_error("Экспорт", str(exc))
            return
        self.status.configure(text="✓ Экспортировано")
        self.app.set_status(f"Настройки экспортированы: {path}")

    def import_settings(self) -> None:
        """Загружает настройки из JSON (с подтверждением через перезапись)."""
        path = self.app.ask_open_file(
            "Импорт настроек", [("JSON", "*.json"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.app.show_error("Импорт", f"Не удалось прочитать файл:\n{exc}")
            return
        from ..config import Settings
        settings = Settings.from_dict(raw)
        self.app.store.save(settings=settings)
        self.load_from_settings()
        self.app.on_settings_saved()
        self.status.configure(text="✓ Импортировано")
        self.app.set_status("Настройки импортированы из файла")

    def open_data_dir(self) -> None:
        path = data_dir()
        self.app.open_path(path)

    def open_videos_dir(self) -> None:
        from ..recorder import videos_dir
        self.app.open_path(videos_dir())

    def toggle_record(self) -> None:
        self.app._toggle_recording()
        self._update_rec_state()

    def _update_rec_state(self) -> None:
        rec = self.app.recorder
        if rec.is_recording:
            self.rec_state.configure(
                text=f"⏺ Идёт запись ({self.rec_fps_var.get()} FPS) — F9 для стопа")
        elif rec.last_path is not None:
            self.rec_state.configure(
                text=f"⏹ Последняя запись: {rec.last_path.name}")
        else:
            self.rec_state.configure(text="⏹ Не записывает")

    def clear_cache(self) -> None:
        from ..paths import cache_dir
        removed = 0
        for file in cache_dir().glob("*"):
            try:
                file.unlink()
                removed += 1
            except OSError:
                pass
        self.status.configure(text=f"Кэш очищен ({removed})")

    def uninstall_mods(self) -> None:
        game_dir = self.app.game_dir()
        if game_dir is None:
            self.app.set_status("Путь к игре не задан")
            return
        if not self.app.ask_yes_no(
            "Удаление модов",
            "Удалить все моды, установленные лаунчером, из игры?\n"
            "(оригинальные файлы будут восстановлены)",
        ):
            return
        from ..installer import InstallManager
        from ..paths import data_dir as _data

        manager = InstallManager(game_dir, self.app.catalog,
                                 manifest_path=_data() / "installed.json")

        def work() -> list:
            return manager.uninstall_all(
                message=lambda m: self.app.runner.post(self.app.set_status, m))

        def done(reports: list) -> None:
            total = sum(getattr(r, "files", 0) for r in reports)
            self.status.configure(text=f"Удалено компонентов: {len(reports)}, файлов: {total}")
            self.app.set_status("Моды удалены из игры")
            if self.app.mods_tab is not None:
                self.app.mods_tab.refresh_components()

        self.app.runner.submit(work, on_done=done,
                               on_error=lambda e: self.app.set_status(str(e)),
                               name="uninstall-all")

    def full_uninstall(self) -> None:
        if not self.app.ask_yes_no(
            "Полное удаление",
            "Удалить моды, все данные лаунчера и саму программу?\n\n"
            "Действие необратимо.",
        ):
            return
        from ..uninstaller import start_full_uninstall

        # Строгая проверка (gta+ samp) может не пройти без SA-MP — тогда
        # ищем каталог шире, чтобы восстановить моды и скрипт оптимизации.
        game_dir = self.app.game_dir() or find_game_dir()
        error = start_full_uninstall(game_dir, self.app.catalog)
        if error:
            self.app.show_error("Удаление", error)
            return
        self.app.set_status("Удаление запущено — лаунчер закроется…")
        self.app.quit_after_uninstall()
