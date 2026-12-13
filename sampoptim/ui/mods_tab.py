"""Вкладка «Моды»: установка компонентов, поиск модов, MoonLoader."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from .. import catalog as cat
from ..installer import InstallManager

if TYPE_CHECKING:
    from ..app import LauncherApp


class ModsTab:
    """Каталог компонентов/модов + поиск по GitHub."""

    def __init__(self, app: LauncherApp, parent: Any) -> None:
        self.app = app
        self.frame = parent
        self._cancel = threading.Event()
        self._busy = False
        self._search_seq = 0
        self._tree_cache: dict[str, list[dict]] = {}
        self._remote_results: list[cat.RemoteMod] = []
        self._local_results: list[cat.CatalogItem] = []
        self._build()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        tk = self.app.tk
        ttk = self.app.ttk

        head = ttk.Frame(self.frame)
        head.pack(fill="x", padx=10, pady=(10, 4))
        ttk.Label(head, text="Поиск модов:").pack(side="left")
        self.search_var = tk.StringVar()
        entry = ttk.Entry(head, textvariable=self.search_var, width=34)
        entry.pack(side="left", padx=6)
        entry.bind("<Return>", lambda e: self.search())
        ttk.Button(head, text="Искать", command=self.search).pack(side="left")
        ttk.Label(head, text="(каталог + MoonLoader-скрипты на GitHub)",
                  style="Dim.TLabel").pack(side="left", padx=8)

        body = ttk.Frame(self.frame)
        body.pack(fill="both", expand=True, padx=10, pady=4)

        # Левая колонка — компоненты (ядра установки).
        left = ttk.Labelframe(body, text="Компоненты (установка в игру)")
        left.pack(side="left", fill="both", expand=True, padx=(0, 5))

        self.comp_tree = ttk.Treeview(left, columns=("name", "state"),
                                      show="headings", height=9, selectmode="browse")
        self.comp_tree.heading("name", text="Компонент")
        self.comp_tree.heading("state", text="Статус")
        self.comp_tree.column("name", width=250, anchor="w")
        self.comp_tree.column("state", width=90, anchor="center")
        self.comp_tree.pack(fill="both", expand=True, padx=4, pady=4)
        self.comp_tree.bind("<<TreeviewSelect>>", lambda e: self._on_comp_select())

        comp_btns = ttk.Frame(left)
        comp_btns.pack(fill="x", padx=4, pady=(0, 6))
        ttk.Button(comp_btns, text="Установить",
                   command=self.install_selected_component).pack(side="left")
        ttk.Button(comp_btns, text="Удалить",
                   command=self.uninstall_selected_component).pack(side="left", padx=6)
        ttk.Button(comp_btns, text="Отмена",
                   command=self.cancel_download).pack(side="left", padx=6)

        # Правая колонка — найденные моды.
        right = ttk.Labelframe(body, text="Найденные моды")
        right.pack(side="left", fill="both", expand=True, padx=(5, 0))

        self.mod_tree = ttk.Treeview(right, columns=("name", "src"),
                                     show="headings", height=9, selectmode="browse")
        self.mod_tree.heading("name", text="Мод")
        self.mod_tree.heading("src", text="Источник")
        self.mod_tree.column("name", width=230, anchor="w")
        self.mod_tree.column("src", width=120, anchor="w")
        self.mod_tree.pack(fill="both", expand=True, padx=4, pady=4)
        self.mod_tree.bind("<<TreeviewSelect>>", lambda e: self._on_mod_select())

        mod_btns = ttk.Frame(right)
        mod_btns.pack(fill="x", padx=4, pady=(0, 6))
        ttk.Button(mod_btns, text="Установить мод",
                   command=self.install_selected_mod).pack(side="left")
        ttk.Button(mod_btns, text="Отмена",
                   command=self.cancel_download).pack(side="left", padx=6)

        # Прогресс + журнал.
        bottom = ttk.Frame(self.frame)
        bottom.pack(fill="x", padx=10, pady=(2, 8))
        self.progress = ttk.Progressbar(bottom, mode="determinate", length=240)
        self.progress.pack(side="left", padx=(0, 8))
        self.log = tk.Text(bottom, height=4, width=70, state="disabled",
                           bg="#14161d", fg="#9aa0b4", insertbackground="#9aa0b4",
                           relief="flat", font=("Consolas", 9))
        self.log.pack(side="left", fill="x", expand=True)

        self.refresh_components()

    # ------------------------------------------------------- служебное UI

    def _log(self, message: str) -> None:
        try:
            self.log.configure(state="normal")
            self.log.insert("end", message + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")
        except Exception:
            pass

    def set_progress(self, done: int, total: int) -> None:
        try:
            if total > 0:
                self.progress.configure(mode="determinate",
                                        maximum=total, value=done)
            else:
                self.progress.configure(mode="indeterminate")
        except Exception:
            pass

    def _manager(self) -> InstallManager | None:
        game_dir = self.app.game_dir()
        if game_dir is None:
            return None
        return InstallManager(game_dir, self.app.catalog)

    # ----------------------------------------------------------- компоненты

    def refresh_components(self) -> None:
        tree = self.comp_tree
        tree.delete(*tree.get_children())
        installed = set()
        manager = self._manager()
        if manager is not None:
            installed = set(manager.installed_ids())
        for item in self.app.catalog.components:
            state = "✓ установлен" if item.id in installed else "—"
            tree.insert("", "end", iid=item.id,
                        values=(item.name, state))
        self._installed = installed

    def _selected_component(self) -> cat.CatalogItem | None:
        selection = self.comp_tree.selection()
        if not selection:
            return None
        return self.app.catalog.get(selection[0])

    def _on_comp_select(self) -> None:
        item = self._selected_component()
        if item is None:
            return
        desc = item.description
        req = ", ".join(item.requires) if item.requires else "—"
        self._log(f"{item.name} | зависимости: {req}")
        if desc:
            self._log(f"  {desc}")

    def install_selected_component(self) -> None:
        item = self._selected_component()
        if item is None:
            self.app.set_status("Выберите компонент слева")
            return
        manager = self._manager()
        if manager is None:
            self.app.set_status("Укажите путь к GTA SA в настройках")
            return
        if self._busy:
            self.app.set_status("Дождитесь окончания текущей установки")
            return
        self._busy = True
        self._cancel.clear()
        self.app.set_status(f"Установка: {item.name}…")

        def work(progress: Any = None) -> object:
            return manager.install(
                item.id,
                message=lambda m: self.app.runner.post(self._log, m),
                progress=lambda d, t: self.app.runner.post(self.set_progress, d, t),
                cancel_event=self._cancel,
            )

        def done(report: object) -> None:
            self._busy = False
            ok = getattr(report, "ok", False)
            msg = getattr(report, "message", "")
            self._log(f"→ {item.name}: {msg}")
            self.app.set_status(msg if ok else f"Ошибка: {msg}")
            self.refresh_components()
            self.app.refresh_mods_status()

        def error(exc: BaseException) -> None:
            self._busy = False
            self._log(f"→ {item.name}: ошибка: {exc}")
            self.app.set_status(f"Ошибка установки: {exc}")
            self.refresh_components()

        self.app.runner.submit(work, on_done=done, on_error=error, name="install")

    def uninstall_selected_component(self) -> None:
        item = self._selected_component()
        if item is None:
            self.app.set_status("Выберите компонент")
            return
        manager = self._manager()
        if manager is None:
            self.app.set_status("Укажите путь к GTA SA")
            return
        if not manager.is_installed(item.id):
            self.app.set_status(f"{item.name} не установлен")
            return

        if not self.app.ask_yes_no(
            "Удаление компонента",
            f"Удалить «{item.name}» из игры?\n"
            "(оригинальные файлы будут восстановлены из бэкапа)",
        ):
            return

        def work() -> object:
            return manager.uninstall(item.id, message=lambda m: self.app.runner.post(self._log, m))

        def done(report: object) -> None:
            msg = getattr(report, "message", "Удалено")
            self._log(f"→ {item.name}: {msg}")
            self.app.set_status(msg)
            self.refresh_components()
            self.app.refresh_mods_status()

        self.app.runner.submit(work, on_done=done,
                               on_error=lambda e: self.app.set_status(str(e)),
                               name="uninstall")

    def cancel_download(self) -> None:
        self._cancel.set()
        self.app.set_status("Отмена загрузки…")

    # ------------------------------------------------------------ поиск модов

    def search(self) -> None:
        query = self.search_var.get().strip()
        if not query:
            self.app.set_status("Введите запрос для поиска модов")
            return
        self.app.set_status(f"Ищем «{query}»…")
        self._search_seq += 1
        seq = self._search_seq

        def work() -> tuple[list[cat.CatalogItem], list[cat.RemoteMod]]:
            return cat.search_mods(query, self.app.catalog,
                                   tree_cache=self._tree_cache)

        def done(result: tuple[list[cat.CatalogItem], list[cat.RemoteMod]]) -> None:
            if seq != self._search_seq:
                return  # устаревший запрос — результат более нового важнее
            local, remote = result
            self._local_results = local
            self._remote_results = remote
            tree = self.mod_tree
            tree.delete(*tree.get_children())
            for i, item in enumerate(local):
                tree.insert("", "end", iid=f"local:{i}",
                            values=(item.name, "каталог"))
            for i, mod in enumerate(remote):
                tree.insert("", "end", iid=f"remote:{i}",
                            values=(f"{mod.name}.lua", mod.repo))
            self.app.set_status(
                f"Найдено: {len(local)} в каталоге, {len(remote)} на GitHub")

        def error(exc: BaseException) -> None:
            if seq == self._search_seq:
                self.app.set_status(f"Ошибка поиска: {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error, name="mod-search")

    def _on_mod_select(self) -> None:
        selection = self.mod_tree.selection()
        if not selection:
            return
        iid = selection[0]
        if iid.startswith("remote:"):
            idx = int(iid.split(":", 1)[1])
            if 0 <= idx < len(self._remote_results):
                mod = self._remote_results[idx]
                self._log(f"{mod.name} ← {mod.repo}/{mod.path}")
        else:
            idx = int(iid.split(":", 1)[1])
            if 0 <= idx < len(self._local_results):
                item = self._local_results[idx]
                self._log(f"{item.name}: {item.description[:120]}")

    def install_selected_mod(self) -> None:
        selection = self.mod_tree.selection()
        if not selection:
            self.app.set_status("Выберите мод в списке справа")
            return
        manager = self._manager()
        if manager is None:
            self.app.set_status("Укажите путь к GTA SA в настройках")
            return
        if self._busy:
            self.app.set_status("Уже идёт установка")
            return

        iid = selection[0]
        if iid.startswith("local:"):
            idx = int(iid.split(":", 1)[1])
            if not (0 <= idx < len(self._local_results)):
                return
            item = self._local_results[idx]
            self._busy = True
            self._cancel.clear()

            def work(progress: Any = None) -> object:
                return manager.install(
                    item.id,
                    message=lambda m: self.app.runner.post(self._log, m),
                    progress=lambda d, t: self.app.runner.post(self.set_progress, d, t),
                    cancel_event=self._cancel,
                )

            def done(report: object) -> None:
                self._busy = False
                msg = getattr(report, "message", "")
                self._log(f"→ {item.name}: {msg}")
                self.app.set_status(msg)
                self.refresh_components()

            self.app.runner.submit(work, on_done=done,
                                   on_error=lambda e: (setattr(self, "_busy", False),
                                                       self.app.set_status(str(e))),
                                   name="install-mod")
            return

        # Удалённый мод из GitHub-поиска: одиночный .lua-файл.
        idx = int(iid.split(":", 1)[1])
        if not (0 <= idx < len(self._remote_results)):
            return
        mod = self._remote_results[idx]
        game_dir = self.app.game_dir()
        if game_dir is None:
            self.app.set_status("Укажите путь к GTA SA")
            return
        from pathlib import Path

        target = game_dir / mod.target
        if target.exists() and not self.app.ask_yes_no(
            "Файл уже существует",
            f"{Path(mod.target).name} уже есть в игре. Перезаписать?",
        ):
            return
        self._busy = True

        def work() -> object:
            from .. import github
            content = github.fetch_file(mod.repo, mod.path)
            # Бэкап перед перезаписью.
            backup_note = ""
            if target.exists():
                from ..paths import backups_dir
                bdir = backups_dir() / "remote_mods"
                bdir.mkdir(parents=True, exist_ok=True)
                import shutil
                bpath = bdir / target.name
                if not bpath.exists():
                    shutil.copy2(target, bpath)
                    backup_note = " (оригинал сохранён в бэкап)"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            return f"Установлен {mod.name}{backup_note}"

        def done(message: object) -> None:
            self._busy = False
            self._log(f"→ {message}")
            self.app.set_status(str(message))

        def error(exc: BaseException) -> None:
            self._busy = False
            self.app.set_status(f"Ошибка: {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error, name="remote-mod")
