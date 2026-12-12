"""Вкладка «Кастомизация»: прямая замена моделей, текстур и файлов игры.

Всё встроено в лаунчер — без сторонних IMG-редакторов:
  * архивы VER2 (gta3.img, player.img, …): замена/извлечение/восстановление
    записей dff/txd/eff с бэкапом оригинала;
  * обычные файлы игры (anim/ped.ifp, data/*, sfx/*…): замена с бэкапом.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import imgtool

if TYPE_CHECKING:
    from ..app import LauncherApp

FILETYPES = [
    ("Модели и текстуры", "*.dff *.txd *.col *.ifp *.eff"),
    ("Все файлы", "*.*"),
]


class CustomTab:
    """Установленные замены + браузер архива IMG."""

    def __init__(self, app: LauncherApp, parent: Any) -> None:
        self.app = app
        self.frame = parent
        self._busy = False
        self._seq = 0
        self._filter_job: str | None = None
        self._entries: list[Any] = []
        self._installed: list[dict] = []
        self._build()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        tk = self.app.tk
        ttk = self.app.ttk

        head = ttk.Frame(self.frame)
        head.pack(fill="x", padx=10, pady=(10, 4))
        ttk.Label(head, text="Прямая замена ресурсов игры",
                  style="Section.TLabel").pack(side="left")
        ttk.Label(
            head,
            text="модели (.dff), текстуры (.txd), эффекты, анимации — "
                 "оригиналы всегда сохраняются в бэкап",
            style="Dim.TLabel",
        ).pack(side="left", padx=10)

        body = ttk.Frame(self.frame)
        body.pack(fill="both", expand=True, padx=10, pady=4)

        # -- Левая колонка: браузер архива --------------------------------
        left = ttk.Labelframe(body, text="Архив IMG (модели/текстуры/эффекты)")
        left.pack(side="left", fill="both", expand=True, padx=(0, 5))

        img_row = ttk.Frame(left)
        img_row.pack(fill="x", padx=6, pady=(6, 2))
        ttk.Label(img_row, text="Архив:").pack(side="left")
        self.img_var = tk.StringVar()
        self.img_box = ttk.Combobox(img_row, textvariable=self.img_var,
                                    state="readonly")
        self.img_box.pack(side="left", fill="x", expand=True, padx=6)
        self.img_box.bind("<<ComboboxSelected>>", lambda _e: self.filter_entries())
        ttk.Button(img_row, text="⟳", width=3,
                   command=self.refresh_archives).pack(side="left")

        search_row = ttk.Frame(left)
        search_row.pack(fill="x", padx=6, pady=2)
        ttk.Label(search_row, text="Поиск:").pack(side="left")
        self.search_var = tk.StringVar()
        entry = ttk.Entry(search_row, textvariable=self.search_var)
        entry.pack(side="left", fill="x", expand=True, padx=6)
        entry.bind("<KeyRelease>", lambda _e: self.schedule_filter())

        table = ttk.Frame(left)
        table.pack(fill="both", expand=True, padx=6, pady=2)
        self.entry_tree = ttk.Treeview(
            table, columns=("name", "size"), show="headings", height=12)
        self.entry_tree.heading("name", text="Файл в архиве")
        self.entry_tree.heading("size", text="Размер")
        self.entry_tree.column("name", width=280, anchor="w")
        self.entry_tree.column("size", width=90, anchor="e")
        scroll = ttk.Scrollbar(table, orient="vertical",
                               command=self.entry_tree.yview)
        self.entry_tree.configure(yscrollcommand=scroll.set)
        self.entry_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        try:
            from .theme import stripe_tree
            stripe_tree(self.entry_tree)
        except Exception:
            pass

        self.entry_count = ttk.Label(left, text="", style="Dim.TLabel")
        self.entry_count.pack(anchor="w", padx=6)

        btns = ttk.Frame(left)
        btns.pack(fill="x", padx=6, pady=(2, 6))
        ttk.Button(btns, text="Заменить…",
                   command=self.replace_selected).pack(side="left")
        ttk.Button(btns, text="Извлечь…",
                   command=self.extract_selected).pack(side="left", padx=6)
        ttk.Button(btns, text="Восстановить",
                   command=self.restore_selected).pack(side="left")

        # -- Правая колонка: установленные замены + файлы игры -------------
        right = ttk.Labelframe(body, text="Установленные замены")
        right.pack(side="left", fill="both", expand=True, padx=(5, 0))

        inst_table = ttk.Frame(right)
        inst_table.pack(fill="both", expand=True, padx=6, pady=(6, 2))
        self.installed_tree = ttk.Treeview(
            inst_table, columns=("what", "where", "when"), show="headings",
            height=12)
        self.installed_tree.heading("what", text="Что заменено")
        self.installed_tree.heading("where", text="Где")
        self.installed_tree.heading("when", text="Когда")
        self.installed_tree.column("what", width=170, anchor="w")
        self.installed_tree.column("where", width=140, anchor="w")
        self.installed_tree.column("when", width=110, anchor="center")
        iscroll = ttk.Scrollbar(inst_table, orient="vertical",
                                command=self.installed_tree.yview)
        self.installed_tree.configure(yscrollcommand=iscroll.set)
        self.installed_tree.pack(side="left", fill="both", expand=True)
        iscroll.pack(side="right", fill="y")
        try:
            from .theme import stripe_tree
            stripe_tree(self.installed_tree)
        except Exception:
            pass

        inst_btns = ttk.Frame(right)
        inst_btns.pack(fill="x", padx=6, pady=(2, 4))
        ttk.Button(inst_btns, text="Восстановить выбранное",
                   command=self.restore_installed_selected).pack(side="left")
        ttk.Button(inst_btns, text="Восстановить всё",
                   command=self.restore_all_installed).pack(side="left", padx=6)

        ttk.Label(right, text="Файлы игры (anim/, data/, sfx/, …)",
                  style="Section.TLabel").pack(anchor="w", padx=6, pady=(8, 0))
        ttk.Label(
            right,
            text="Замена существующего файла с сохранением оригинала: "
                 "выберите новый файл, лаунчер сам найдёт цель в игре.",
            style="Dim.TLabel", wraplength=380,
        ).pack(anchor="w", padx=6, pady=(2, 4))
        loose_row = ttk.Frame(right)
        loose_row.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(loose_row, text="Заменить файл игры…",
                   command=self.replace_loose_flow).pack(side="left")

        # -- Прогресс и статус --------------------------------------------
        bottom = ttk.Frame(self.frame)
        bottom.pack(fill="x", padx=10, pady=(2, 8))
        self.progress = ttk.Progressbar(bottom, mode="determinate", length=240)
        self.progress.pack(side="left", padx=(0, 10))
        self.status = ttk.Label(bottom, text="", style="Dim.TLabel")
        self.status.pack(side="left", fill="x", expand=True)

        self.refresh_archives()
        self.refresh_installed()

    # ------------------------------------------------------------ служебное

    def _game_dir(self) -> Path | None:
        return self.app.game_dir()

    def _set_status(self, text: str) -> None:
        try:
            self.status.configure(text=text)
        except Exception:
            pass

    def _set_progress(self, done: int, total: int) -> None:
        try:
            if total > 0:
                self.progress.configure(mode="determinate",
                                        maximum=total, value=done)
            else:
                self.progress.configure(mode="indeterminate")
        except Exception:
            pass

    # ---------------------------------------------------------- архив IMG

    def refresh_archives(self) -> None:
        game_dir = self._game_dir()
        if game_dir is None:
            self.img_box.configure(values=())
            self.img_var.set("")
            self._set_status("Укажите путь к GTA SA в настройках")
            return
        files = imgtool.find_img_files(game_dir)
        values = [str(f) for f in files]
        self.img_box.configure(values=values)
        current = self.img_var.get()
        if current not in values:
            self.img_var.set(values[0] if values else "")
        if not values:
            self._set_status("В каталоге игры не найдено архивов .img")
            return
        self._set_status(f"Архивов найдено: {len(values)}")
        self.filter_entries()

    def schedule_filter(self) -> None:
        """Отложенный запуск фильтра: не читаем архив на каждую клавишу.

        Каждый ``KeyRelease`` порождал поток, читающий каталог IMG —
        при быстром вводе это десятки лишних потоков.
        """
        if self._filter_job:
            try:
                self.app.root.after_cancel(self._filter_job)
            except Exception:
                pass
            self._filter_job = None
        self._filter_job = str(self.app.root.after(250, self._run_scheduled_filter))

    def _run_scheduled_filter(self) -> None:
        self._filter_job = None
        self.filter_entries()

    def filter_entries(self) -> None:
        raw = self.img_var.get().strip()
        if not raw:
            self.entry_tree.delete(*self.entry_tree.get_children())
            self.entry_count.configure(text="")
            return
        img_path = Path(raw)
        needle = self.search_var.get().strip()
        self._seq += 1
        seq = self._seq

        def work() -> tuple[list[Any], int]:
            return imgtool.list_entries(img_path, needle, limit=300)

        def done(result: tuple[list[Any], int]) -> None:
            if seq != self._seq:
                return  # устаревший запрос
            entries, total = result
            # Запоминаем, что было выбрано, чтобы не сбивать выделение
            # после замены/фильтра (иначе «Восстановить» теряет объект).
            prev = self._selected_entry()
            prev_name = prev.name if prev else None
            self._entries = entries
            tree = self.entry_tree
            tree.delete(*tree.get_children())
            from .theme import row_tag
            for index, entry in enumerate(entries):
                tree.insert("", "end", iid=str(index),
                            values=(entry.name, f"{entry.byte_size // 1024} КБ"),
                            tags=(row_tag(index),))
            if prev_name is not None:
                for index, entry in enumerate(entries):
                    if entry.name == prev_name:
                        try:
                            tree.selection_set(str(index))
                        except Exception:
                            pass
                        break
            shown = len(entries)
            text = f"Показано: {shown}" + (f" из {total}" if total > shown else "")
            self.entry_count.configure(text=text)
            self._set_status(f"{img_path.name}: {total} записей")

        def error(exc: BaseException) -> None:
            if seq == self._seq:
                self._set_status(f"Ошибка чтения архива: {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error,
                               name="img-list")

    def _selected_entry(self) -> Any | None:
        selection = self.entry_tree.selection()
        if not selection:
            return None
        try:
            index = int(selection[0])
        except ValueError:
            return None
        if 0 <= index < len(self._entries):
            return self._entries[index]
        return None

    # ------------------------------------------------------------ действия

    def replace_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            self._set_status("Выберите файл в списке архива")
            return
        img_raw = self.img_var.get().strip()
        if not img_raw:
            self._set_status("Сначала выберите архив")
            return
        if self._busy:
            self._set_status("Дождитесь окончания текущей операции")
            return
        source = self.app.ask_open_file(
            f"Замена «{entry.name}»", FILETYPES)
        if not source:
            return
        img_path = Path(img_raw)
        self._busy = True
        self._set_progress(0, 0)
        self._set_status(f"Замена {entry.name}…")

        def work() -> str:
            return imgtool.replace_entry(
                self._game_dir() or Path(), img_path, entry.name,
                Path(source),
                progress=lambda d, t: self.app.runner.post(self._set_progress, d, t),
                message=lambda m: self.app.runner.post(self._set_status, m),
            )

        def done(mode: str) -> None:
            self._busy = False
            self._set_progress(1, 1)
            self._set_status(f"✓ {entry.name} заменён ({mode})")
            self.refresh_installed()
            self.filter_entries()

        def error(exc: BaseException) -> None:
            self._busy = False
            self._set_status(f"Ошибка: {exc}")
            self.app.show_error("Замена в IMG", str(exc))

        self.app.runner.submit(work, on_done=done, on_error=error,
                               name="img-replace")

    def extract_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            self._set_status("Выберите файл в списке архива")
            return
        img_raw = self.img_var.get().strip()
        if not img_raw:
            return
        suffix = Path(entry.name).suffix or ".bin"
        dest = self.app.ask_save_file(
            f"Извлечь «{entry.name}»", suffix, entry.name)
        if not dest:
            return

        def work() -> str:
            imgtool.extract_entry(Path(img_raw), entry.name, Path(dest))
            return str(dest)

        def done(path: str) -> None:
            self._set_status(f"✓ Извлечено: {path}")

        def error(exc: BaseException) -> None:
            self._set_status(f"Ошибка: {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error,
                               name="img-extract")

    def restore_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            self._set_status("Выберите файл в списке архива")
            return
        img_raw = self.img_var.get().strip()
        if not img_raw:
            return
        img_path = Path(img_raw)
        name = entry.name
        if not self.app.ask_yes_no(
                "Восстановление",
                f"Вернуть оригинальные данные «{name}» из бэкапа?"):
            return

        def work() -> bool:
            return imgtool.restore_entry(
                img_path, name,
                message=lambda m: self.app.runner.post(self._set_status, m))

        def done(ok: bool) -> None:
            if ok:
                self._set_status(f"✓ Оригинал восстановлен: {name}")
                self.refresh_installed()
                self.filter_entries()
            else:
                self._set_status(f"Бэкап для «{name}» не найден — замены не было")

        def error(exc: BaseException) -> None:
            self._set_status(f"Ошибка: {exc}")
            self.app.show_error("Восстановление", str(exc))

        self.app.runner.submit(work, on_done=done, on_error=error,
                               name="img-restore")

    # ------------------------------------------------------- файлы игры

    def replace_loose_flow(self) -> None:
        game_dir = self._game_dir()
        if game_dir is None:
            self._set_status("Укажите путь к GTA SA в настройках")
            return
        if self._busy:
            self._set_status("Дождитесь окончания текущей операции")
            return
        source = self.app.ask_open_file("Замена файла игры", FILETYPES)
        if not source:
            return
        suggestion = imgtool.suggest_loose_target(
            game_dir, Path(source).name) or Path(source).name
        target = self.app.ask_text(
            "Файл в игре",
            "Относительный путь к заменяемому файлу (от корня игры).\n"
            "Файл должен уже существовать — замена только «своих» файлов.\n\n"
            "Например: anim/ped.ifp, data/handling.cfg, sfx/GENRL.DAT",
            initial=suggestion,
        )
        if not target:
            return
        target = target.strip()
        if not target:
            return
        self._busy = True
        self._set_status(f"Замена {target}…")

        def work() -> str:
            imgtool.replace_loose_file(
                game_dir, target, Path(source),
                message=lambda m: self.app.runner.post(self._set_status, m))
            return target

        def done(rel: str) -> None:
            self._busy = False
            self._set_status(f"✓ Заменён файл: {rel}")
            self.refresh_installed()

        def error(exc: BaseException) -> None:
            self._busy = False
            self._set_status(f"Ошибка: {exc}")
            self.app.show_error("Замена файла", str(exc))

        self.app.runner.submit(work, on_done=done, on_error=error,
                               name="loose-replace")

    # --------------------------------------------------- установленные

    def refresh_installed(self) -> None:
        def work() -> list[dict]:
            rows = []
            for rec in imgtool.installed_replacements():
                rows.append({
                    "kind": "img",
                    "what": rec["entry"],
                    "where": Path(rec["img"]).name,
                    "when": rec["at"][:16].replace("T", " "),
                    "img": rec["img"],
                })
            for rec in imgtool.installed_loose_replacements():
                rows.append({
                    "kind": "loose",
                    "what": Path(rec["target"]).name,
                    "where": str(Path(rec["target"]).parent) or "игра",
                    "when": rec["at"][:16].replace("T", " "),
                    "target": rec["target"],
                })
            return rows

        def done(rows: list[dict]) -> None:
            self._installed = rows
            tree = self.installed_tree
            tree.delete(*tree.get_children())
            from .theme import row_tag
            for index, row in enumerate(rows):
                iid = f"{row['kind']}:{index}"
                tree.insert("", "end", iid=iid,
                            values=(row["what"], row["where"], row["when"]),
                            tags=(row_tag(index),))

        self.app.runner.submit(work, on_done=done, name="installed-list")

    def _selected_installed(self) -> dict | None:
        selection = self.installed_tree.selection()
        if not selection:
            return None
        try:
            kind, index = selection[0].split(":", 1)
            row = self._installed[int(index)]
        except (ValueError, IndexError):
            return None
        if row["kind"] != kind:
            return None
        return row

    def restore_installed_selected(self) -> None:
        row = self._selected_installed()
        if row is None:
            self._set_status("Выберите замену в списке справа")
            return
        if not self.app.ask_yes_no(
                "Восстановление",
                f"Вернуть оригинал «{row['what']}»?"):
            return
        self._restore_rows([row])

    def restore_all_installed(self) -> None:
        if not self._installed:
            self._set_status("Установленных замен нет")
            return
        if not self.app.ask_yes_no(
                "Восстановление всех",
                f"Вернуть оригиналы для всех замен ({len(self._installed)})?"):
            return
        self._restore_rows(list(self._installed))

    def _restore_rows(self, rows: list[dict]) -> None:
        if self._busy:
            self._set_status("Дождитесь окончания текущей операции")
            return
        self._busy = True

        def work() -> tuple[int, list[str]]:
            restored = 0
            errors: list[str] = []
            for row in rows:
                try:
                    if row["kind"] == "img":
                        ok = imgtool.restore_entry(
                            Path(row["img"]), row["what"],
                            message=lambda m: self.app.runner.post(
                                self._set_status, m))
                    else:
                        ok = imgtool.restore_loose_file(
                            row["target"],
                            message=lambda m: self.app.runner.post(
                                self._set_status, m))
                    if ok:
                        restored += 1
                except imgtool.ImgError as exc:
                    errors.append(str(exc))
            return restored, errors

        def done(result: tuple[int, list[str]]) -> None:
            restored, errors = result
            self._busy = False
            parts = [f"✓ Восстановлено: {restored}"]
            if errors:
                parts.append(f"ошибок: {len(errors)}")
            self._set_status("; ".join(parts))
            if errors:
                self.app.show_error("Восстановление", "\n".join(errors[:5]))
            self.refresh_installed()
            self.filter_entries()

        def error(exc: BaseException) -> None:
            self._busy = False
            self._set_status(f"Ошибка: {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error,
                               name="restore-many")
