"""Вкладка «Серверы»: список интернет, избранное, история, поиск, подключение."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .. import servers as srv
from ..query import QueryError, SampQuerier, ServerInfo
from .theme import row_tag, stripe_tree

if TYPE_CHECKING:
    from ..app import LauncherApp

COLUMNS = ("fav", "hostname", "players", "gamemode", "language", "ping", "ip")
HEADINGS = {
    "fav": ("★", 28),
    "hostname": ("Название", 330),
    "players": ("Игроки", 80),
    "gamemode": ("Режим", 150),
    "language": ("Язык", 110),
    "ping": ("Пинг", 70),
    "ip": ("IP", 160),
}
SORT_KEYS = {
    "Игроки": "players",
    "Пинг": "ping",
    "Название": "name",
    "IP": "ip",
}


class ServersTab:
    """Всё, что связано со списком серверов и подключением."""

    def __init__(self, app: LauncherApp, parent: Any) -> None:
        self.app = app
        self.frame = parent
        self.all_servers: list[ServerInfo] = []
        self.shown: list[ServerInfo] = []
        self.source_mode = "internet"     # internet | favorites | history
        self._refreshing = False
        # Состояние сортировки: ключ, направление и столбец с индикатором ▲/▼.
        self._sort_key: str | None = None
        self._sort_reverse = False
        self._indicator_col: str | None = None
        self._build()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        tk = self.app.tk
        ttk = self.app.ttk

        top = ttk.Frame(self.frame)
        top.pack(fill="x", padx=10, pady=(10, 4))

        ttk.Label(top, text="Поиск:").pack(side="left")
        self.search_var = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.search_var, width=28)
        entry.pack(side="left", padx=(4, 8))
        # Фильтрация — через trace на search_var (см. низ _build):
        # отдельный KeyRelease выполнял apply_filters дважды за клавишу.

        self.hide_password = tk.BooleanVar(value=False)
        self.hide_full = tk.BooleanVar(value=False)
        self.hide_empty = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Без пароля", variable=self.hide_password,
                        command=self.apply_filters).pack(side="left", padx=4)
        ttk.Checkbutton(top, text="Не полные", variable=self.hide_full,
                        command=self.apply_filters).pack(side="left", padx=4)
        ttk.Checkbutton(top, text="С местами", variable=self.hide_empty,
                        command=self.apply_filters).pack(side="left", padx=4)

        ttk.Label(top, text="Сортировка:").pack(side="left", padx=(10, 4))
        self.sort_var = tk.StringVar(value="Игроки")
        sort_box = ttk.Combobox(top, textvariable=self.sort_var, values=list(SORT_KEYS),
                                state="readonly", width=10)
        sort_box.pack(side="left")
        sort_box.bind("<<ComboboxSelected>>", lambda e: self.on_sort_selected())

        toolbar = ttk.Frame(self.frame)
        toolbar.pack(fill="x", padx=10, pady=4)

        self.src_var = tk.StringVar(value="internet")
        for value, label in (("internet", "Интернет"), ("favorites", "Избранное"),
                             ("history", "История")):
            ttk.Radiobutton(toolbar, text=label, value=value, variable=self.src_var,
                            command=self.switch_source).pack(side="left", padx=(0, 8))

        self.refresh_btn = ttk.Button(toolbar, text="⟳ Обновить", command=self.refresh)
        self.refresh_btn.pack(side="left", padx=4)
        ttk.Button(toolbar, text="＋ По IP", command=self.add_by_ip_dialog).pack(side="left", padx=4)
        ttk.Button(toolbar, text="📋 Импорт", command=self.import_servers_dialog).pack(
            side="left", padx=4)
        self.fav_btn = ttk.Button(toolbar, text="☆ В избранное", command=self.toggle_favorite)
        self.fav_btn.pack(side="left", padx=4)
        ttk.Button(toolbar, text="★ Все показанные",
                   command=self.add_all_shown_to_favorites).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Пингануть", command=self.ping_visible).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Прямое подключение",
                   command=self.direct_connect_dialog).pack(side="left", padx=4)
        ttk.Button(toolbar, text="▶ Играть", style="Accent.TButton",
                   command=self.connect_selected).pack(side="right", padx=4)

        # Таблица
        table_frame = ttk.Frame(self.frame)
        table_frame.pack(fill="both", expand=True, padx=10, pady=(4, 4))

        self.tree = ttk.Treeview(table_frame, columns=COLUMNS, show="headings",
                                 selectmode="browse")
        for col in COLUMNS:
            title, width = HEADINGS[col]
            anchor = "center" if col in ("fav", "players", "ping") else "w"
            self.tree.heading(col, text=title,
                              command=lambda c=col: self.sort_by_column(c))
            self.tree.column(col, width=width, anchor=anchor,
                             stretch=(col == "hostname"))
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        stripe_tree(self.tree)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.connect_selected())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._on_select())

        # Быстрый вход: последние серверы — один клик.
        self.quick_frame = ttk.Frame(self.frame)
        self.quick_frame.pack(fill="x", padx=10, pady=(0, 2))
        self.update_quick_links()

        bottom = ttk.Frame(self.frame)
        bottom.pack(fill="x", padx=10, pady=(0, 6))
        ttk.Button(bottom, text="Подключиться к выбранному",
                   command=self.connect_selected).pack(side="left")
        ttk.Button(bottom, text="Удалить из избранного",
                   command=self.remove_favorite).pack(side="left", padx=6)
        self.info_label = ttk.Label(bottom, text="", style="Dim.TLabel")
        self.info_label.pack(side="right")

        self.search_var.trace_add("write", lambda *_: self.apply_filters())

    # ------------------------------------------------------------- данные

    def switch_source(self) -> None:
        self.source_mode = self.src_var.get()
        if self.source_mode == "internet":
            if self.all_servers:
                self.apply_filters()
            else:
                self.refresh()
        else:
            self.load_from_settings()
            self.apply_filters()

    def load_from_settings(self) -> None:
        settings = self.app.store.settings
        raw = settings.favorites if self.source_mode == "favorites" else settings.history
        self.all_servers = [ServerInfo.from_dict(d) for d in raw]

    def refresh(self) -> None:
        if self._refreshing:
            return
        if self.src_var.get() != "internet":
            self.src_var.set("internet")
            self.source_mode = "internet"
        self._refreshing = True
        self.refresh_btn.configure(state="disabled")
        self.app.set_status("Загрузка списка серверов…")

        def work() -> list[ServerInfo]:
            return srv.fetch_masterlist()

        def done(result: list[ServerInfo]) -> None:
            self._refreshing = False
            self.refresh_btn.configure(state="normal")
            self.all_servers = result
            self.app.set_status(f"Серверов в списке: {len(result)}")
            # Кэш на диск, чтобы открываться мгновенно офлайн.
            try:
                from ..paths import cache_dir
                (cache_dir() / "servers_cache.json").write_text(
                    srv.servers_to_cache(result), encoding="utf-8")
            except OSError:
                pass
            self.apply_filters()
            if self.app.store.settings.auto_refresh_servers:
                self.app.schedule_auto_refresh()

        def error(exc: BaseException) -> None:
            self._refreshing = False
            self.refresh_btn.configure(state="normal")
            cached = self.load_cache()
            if cached:
                self.all_servers = cached
                self.apply_filters()
                self.app.set_status(f"Офлайн-кэш: {len(cached)} серверов ({exc})")
            else:
                self.app.set_status(f"Ошибка загрузки списка: {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error, name="masterlist")

    def load_cache(self) -> list[ServerInfo]:
        try:
            from ..paths import cache_dir
            payload = (cache_dir() / "servers_cache.json").read_text(encoding="utf-8")
        except OSError:
            return []
        return srv.servers_from_cache(payload)

    # ------------------------------------------------------------- сортировка

    @staticmethod
    def _natural_reverse(key: str) -> bool:
        """Штатное направление ключа (как в комбоксе по умолчанию)."""
        return key == "players"   # больше игроков — первым; остальное — по возрастанию

    @staticmethod
    def _column_for(key: str) -> str:
        """Представитель ключа среди столбцов (для индикатора ▲/▼)."""
        return {"players": "players", "ping": "ping",
                "name": "hostname", "ip": "ip"}.get(key, "players")

    def _sorted_rows(self, rows: list, key: str, reverse: bool) -> list:
        """Сортировка с учётом направления для всех ключей.

        ``sort_servers`` для name/ip игнорирует reverse, а ping всегда
        ставит «нет данных» в конец — эти случаи разворачиваем вручную.
        """
        if key == "players":
            return srv.sort_servers(rows, key=key, reverse=reverse)
        out = srv.sort_servers(rows, key=key)
        if not reverse:
            return out
        if key == "ping":
            known = [s for s in out if s.ping >= 0]
            unknown = [s for s in out if s.ping < 0]
            return known[::-1] + unknown
        return out[::-1]

    def _update_heading_indicators(self) -> None:
        for col in COLUMNS:
            base = HEADINGS[col][0]
            if col == self._indicator_col:
                base += " ▼" if self._sort_reverse else " ▲"
            self.tree.heading(col, text=base)

    def _update_tab_badge(self) -> None:
        """Счётчик серверов в заголовке вкладки."""
        try:
            idx = self.app.notebook.index(self.frame)
            total = len(self.all_servers)
            text = f"  Серверы · {total}  " if total else "  Серверы  "
            self.app.notebook.tab(idx, text=text)
        except Exception:
            pass

    def on_sort_selected(self) -> None:
        """Смена сортировки через комбокс — всегда штатное направление."""
        key = SORT_KEYS.get(self.sort_var.get(), "players")
        self._sort_key = key
        self._sort_reverse = self._natural_reverse(key)
        self._indicator_col = self._column_for(key)
        self.apply_filters()

    def apply_filters(self) -> None:
        if self.source_mode == "internet" and not self.all_servers:
            self.all_servers = self.load_cache()
        source = self.all_servers
        if self.source_mode != "internet":
            self.load_from_settings()
            source = self.all_servers
        filtered = srv.filter_servers(
            source,
            search=self.search_var.get(),
            hide_password=self.hide_password.get(),
            hide_full=self.hide_full.get(),
            hide_empty=self.hide_empty.get(),
        )
        sort_key = SORT_KEYS.get(self.sort_var.get(), "players")
        # Направление последнего клика по заголовку сохраняется, пока
        # сортировка не сменилась на другой ключ (иначе — штатное).
        if self._sort_key == sort_key:
            reverse = self._sort_reverse
        else:
            reverse = self._natural_reverse(sort_key)
        self._sort_key = sort_key
        self._sort_reverse = reverse
        if self._indicator_col is None:
            self._indicator_col = self._column_for(sort_key)
        self.shown = self._sorted_rows(filtered, sort_key, reverse)
        self._update_heading_indicators()
        self.repopulate()

    def sort_by_column(self, column: str) -> None:
        """Клик по заголовку: первый клик — штатное направление,
        повторный — обратное (▲/▼ на столбце)."""
        mapping = {"players": "players", "ping": "ping", "hostname": "name",
                   "ip": "ip", "gamemode": "name", "language": "name"}
        key = mapping.get(column, "players")
        if self._sort_key == key:
            reverse = not self._sort_reverse
        else:
            reverse = self._natural_reverse(key)
        self._sort_key = key
        self._sort_reverse = reverse
        self._indicator_col = column
        # Комбокс синхронизируем (программная смена не вызывает событие).
        title = next((t for t, k in SORT_KEYS.items() if k == key), None)
        if title:
            self.sort_var.set(title)
        self.shown = self._sorted_rows(self.shown, key, reverse)
        self._update_heading_indicators()
        self.repopulate()

    def repopulate(self) -> None:
        tree = self.tree
        try:
            prev_selection = tree.selection()
        except Exception:
            prev_selection = ()
        favorites = self.app.store.settings.favorites
        tree.delete(*tree.get_children())
        inserted: set[str] = set()
        for index, info in enumerate(self.shown[:800]):
            star = "★" if srv.is_favorite(favorites, info.key) else ""
            ping = "—" if info.ping < 0 else str(info.ping)
            tree.insert("", "end", iid=info.key, values=(
                star,
                info.hostname or f"{info.ip}:{info.port}",
                info.players_str,
                info.gamemode or "",
                info.language or "",
                ping,
                info.address,
            ), tags=(row_tag(index),))
            inserted.add(info.key)
        # Сохраняем выделение: иначе оно терялось при каждой клавише
        # поиска и после «Пингануть» — приходилось выбирать заново.
        keep = [k for k in prev_selection if k in inserted]
        if keep:
            try:
                tree.selection_set(keep[0])
            except Exception:
                pass
        elif prev_selection:
            try:
                tree.selection_clear()
            except Exception:
                pass
        total = len(self.shown)
        self.info_label.configure(text=f"Показано: {min(total, 800)} из {total}")
        self._update_tab_badge()

    def _selected(self) -> ServerInfo | None:
        tree = self.tree
        selection = tree.selection()
        if not selection:
            return None
        key = selection[0]
        for info in self.shown:
            if info.key == key:
                return info
        # Возможно, строка из избранного/истории.
        for info in self.all_servers:
            if info.key == key:
                return info
        return None

    def _on_select(self) -> None:
        info = self._selected()
        if info is None:
            return
        # Лёгкий пинг выбранного сервера (в фоне).
        if info.ping < 0 and info.ip:
            self.app.runner.submit(
                lambda: SampQuerier(timeout=1.5).ping(info.ip, info.port),
                on_done=lambda p, i=info: self._set_ping(i, p),
                on_error=lambda e, i=info: None,
                name="ping-one",
            )

    def _set_ping(self, info: ServerInfo, ping: int) -> None:
        info.ping = int(ping)
        tree = self.tree
        if tree.exists(info.key):
            values = list(tree.item(info.key, "values"))
            if len(values) >= 6:
                values[5] = str(info.ping)
                tree.item(info.key, values=values)

    # ------------------------------------------------------------ действия

    def ping_visible(self) -> None:
        targets = [i for i in self.shown[:200] if i.ping < 0]
        if not targets:
            self.app.set_status("Пинговать нечего — обновите список")
            return
        self.app.set_status(f"Пингуем {len(targets)} серверов…")
        querier = SampQuerier(timeout=1.5)

        def work(progress: Any = None) -> dict[str, int]:
            results: dict[str, int] = {}
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=32, thread_name_prefix="ping") as pool:
                futures = {
                    pool.submit(querier.ping, i.ip, i.port): i for i in targets
                }
                for done_count, (fut, info) in enumerate(futures.items(), 1):
                    try:
                        results[info.key] = fut.result()
                    except (QueryError, OSError):
                        results[info.key] = -1
                    if progress:
                        progress(done_count, len(targets))
            return results

        def done(results: dict[str, int]) -> None:
            for info in self.shown:
                if info.key in results:
                    info.ping = results[info.key]
            self.apply_filters()
            ok = sum(1 for v in results.values() if v >= 0)
            self.app.set_status(f"Ответили: {ok}/{len(results)}")

        def on_progress(done_count: int, total: int) -> None:
            self.app.runner.post(
                self.app.set_status, f"Пингуем: {done_count}/{total}…")

        self.app.runner.submit(work, on_done=done, on_progress=on_progress,
                               on_error=lambda e: self.app.set_status(str(e)),
                               name="ping-list")

    def toggle_favorite(self) -> None:
        info = self._selected()
        if info is None:
            self.app.set_status("Выберите сервер в списке")
            return
        settings = self.app.store.settings
        if srv.is_favorite(settings.favorites, info.key):
            settings.favorites = srv.remove_favorite(settings.favorites, info.key)
            self.app.save_settings()
            self.app.set_status("Убрано из избранного")
        else:
            settings.favorites = srv.add_favorite(settings.favorites, info)
            self.app.save_settings()
            self.app.set_status("Добавлено в избранное ★")
        self.apply_filters()

    def remove_favorite(self) -> None:
        info = self._selected()
        if info is None:
            self.app.set_status("Выберите сервер")
            return
        settings = self.app.store.settings
        settings.favorites = srv.remove_favorite(settings.favorites, info.key)
        self.app.save_settings()
        self.apply_filters()
        self.app.set_status("Удалено из избранного")

    def add_by_ip_dialog(self) -> None:
        address = self.app.ask_string(
            "Добавить сервер по IP",
            "Введите адрес (ip или ip:port):",
            initialvalue="",
        )
        if not address:
            return
        try:
            info = srv.make_manual_server(address)
        except QueryError as exc:
            self.app.show_error("Некорректный адрес", str(exc))
            return

        def work() -> ServerInfo:
            return SampQuerier(timeout=2.0).full_query(info.ip, info.port)

        def done(queried: ServerInfo) -> None:
            settings = self.app.store.settings
            settings.favorites = srv.add_favorite(settings.favorites, queried)
            self.app.save_settings()
            if self.src_var.get() != "favorites":
                self.src_var.set("favorites")
                self.source_mode = "favorites"
            self.apply_filters()
            self.app.set_status(f"Добавлено: {queried.hostname or queried.address}")

        def error(exc: BaseException) -> None:
            # Сервер не ответил — всё равно добавляем (офлайн).
            settings = self.app.store.settings
            settings.favorites = srv.add_favorite(settings.favorites, info)
            self.app.save_settings()
            self.src_var.set("favorites")
            self.source_mode = "favorites"
            self.apply_filters()
            self.app.set_status(f"Добавлено (нет ответа): {info.address} — {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error, name="add-ip")

    def connect_selected(self) -> None:
        info = self._selected()
        if info is None:
            self.app.set_status("Выберите сервер для подключения")
            return
        self.app.connect_to_server(info)

    def direct_connect_dialog(self) -> None:
        address = self.app.ask_string(
            "Прямое подключение",
            "Адрес сервера (ip:port):",
        )
        if not address:
            return
        try:
            info = srv.make_manual_server(address)
        except QueryError as exc:
            self.app.show_error("Ошибка", str(exc))
            return
        self.app.connect_to_server(info)

    # ------------------------------------------------------------ импорт/массовое

    def import_servers_dialog(self) -> None:
        """Вставка списка адресов (по одному в строке) в избранное."""
        text = self.app.ask_text(
            "Импорт серверов",
            "Вставьте адреса — по одному в строке (ip или ip:port).\n"
            "Строки, начинающиеся с #, игнорируются.\n\n"
            "Пример:\n5.101.0.10:7777\n185.22.153.110\n# мой сервер",
        )
        if not text:
            return
        added_new = 0
        bad: list[str] = []
        settings = self.app.store.settings
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                info = srv.make_manual_server(line)
            except QueryError:
                bad.append(line)
                continue
            before = len(settings.favorites)
            settings.favorites = srv.add_favorite(settings.favorites, info)
            if len(settings.favorites) != before:
                added_new += 1
        if added_new == 0 and not bad:
            self.app.set_status("Импорт: пустой список")
            return
        self.app.save_settings()
        self.src_var.set("favorites")
        self.source_mode = "favorites"
        self.apply_filters()
        note = f", отброшено адресов: {len(bad)}" if bad else ""
        if added_new:
            self.app.set_status(f"Импорт завершён: добавлено {added_new}{note}")
        else:
            self.app.show_error(
                "Импорт",
                "Ни один адрес не распознан.\n"
                "Пример: 5.101.0.10:7777 или 185.22.153.110" + note,
            )

    def add_all_shown_to_favorites(self) -> None:
        """Добавляет все показанные (отфильтрованные) серверы в избранное."""
        if not self.shown:
            self.app.set_status("Список пуст — обновите серверы")
            return
        settings = self.app.store.settings
        added = 0
        for info in self.shown:
            before = len(settings.favorites)
            settings.favorites = srv.add_favorite(settings.favorites, info)
            if len(settings.favorites) != before:
                added += 1
        if added:
            self.app.save_settings()
        self.repopulate()
        if added:
            self.app.set_status(f"В избранное добавлено: {added}")
        else:
            self.app.set_status("Все показанные серверы уже в избранном")

    # ----------------------------------------------------------- быстрый вход

    def update_quick_links(self) -> None:
        """Кнопки «▶ недавние серверы» под таблицей."""
        frame = getattr(self, "quick_frame", None)
        if frame is None:
            return
        ttk = self.app.ttk
        for child in frame.winfo_children():
            try:
                child.destroy()
            except Exception:
                pass
        recents = self.app.store.settings.last_servers[:3]
        ttk.Label(frame, text="Быстрый вход:", style="Dim.TLabel").pack(
            side="left", padx=(0, 6))
        if not recents:
            ttk.Label(frame, text="—", style="Dim.TLabel").pack(side="left")
            return
        for raw in recents:
            info = ServerInfo.from_dict(raw)
            title = (info.hostname or info.address)
            if len(title) > 26:
                title = title[:24] + "…"
            ttk.Button(
                frame, style="Ghost.TButton",
                text=f"▶ {title}",
                command=lambda i=info: self.app.connect_to_server(i),
            ).pack(side="left", padx=2)
