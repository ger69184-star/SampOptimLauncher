"""Вкладка «Оптимизация»: всё, что регулируется в меню лаунчера."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..config import PRESETS, OptimizeSettings
from ..paths import is_game_dir, optimizer_config_path, optimizer_script_path

if TYPE_CHECKING:
    from ..app import LauncherApp

PRESET_TITLES = [
    ("max_fps", "⚡ Максимальный FPS"),
    ("balanced", "⚖ Сбалансировано"),
    ("beautiful", "🎨 Красиво"),
    ("custom", "🛠 Свой набор"),
]
FPS_TITLES = {30: "30 (стабильно)", 60: "60 (рекомендуется)",
              100: "100", 120: "120", 0: "Без лимита"}


class OptimizeTab:
    """Ползунки и переключатели оптимизации + применение настроек."""

    def __init__(self, app: LauncherApp, parent: Any) -> None:
        self.app = app
        self.frame = parent
        self._updating = False
        self._build()
        self.load_from_settings()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        tk = self.app.tk
        ttk = self.app.ttk

        top = ttk.Frame(self.frame)
        top.pack(fill="x", padx=12, pady=(10, 6))
        ttk.Label(top, text="Пресет:").pack(side="left")
        self.preset_var = tk.StringVar(value="balanced")
        box = ttk.Combobox(top, textvariable=self.preset_var,
                           values=[t for _, t in PRESET_TITLES],
                           state="readonly", width=24)
        box.pack(side="left", padx=6)
        box.bind("<<ComboboxSelected>>", lambda e: self.apply_preset())
        self.preset_hint = ttk.Label(
            top,
            text="Пресет меняет ползунки — всё можно настроить вручную.",
            style="Dim.TLabel",
        )
        self.preset_hint.pack(side="left", padx=8)

        body = ttk.Frame(self.frame)
        body.pack(fill="both", expand=True, padx=12, pady=4)

        # -- Левая колонка: производительность ----------------------------
        perf = ttk.Labelframe(body, text="Производительность (FPS)")
        perf.pack(side="left", fill="both", expand=True, padx=(0, 6))

        self.sliders: dict[str, Any] = {}
        rows = [
            ("far_clip", "Дальность прорисовки", 0.2, 2.0, 0.05),
            ("fog_start", "Дальность тумана", 0.2, 2.0, 0.05),
            ("clouds", "Плотность облаков", 0.0, 1.0, 0.05),
        ]
        for key, title, lo, hi, resolution in rows:
            row = ttk.Frame(perf)
            row.pack(fill="x", padx=8, pady=4)
            label = ttk.Label(row, text=title, width=24, anchor="w")
            label.pack(side="left")
            var = tk.DoubleVar(value=0.75)
            scale = ttk.Scale(row, from_=lo, to=hi, variable=var,
                              length=170, command=lambda _v, k=key: self._on_slider(k))
            scale.pack(side="left", padx=4)
            value_lbl = ttk.Label(row, text="0.75", width=6, anchor="e")
            value_lbl.pack(side="left")
            self.sliders[key] = (var, value_lbl, resolution)

        self.flags: dict[str, Any] = {}
        for key, title, hint in [
            ("particles", "Частицы выкл.", "Убирает дым, пыль, осадки — заметный прирост FPS"),
            ("shadows", "Тени выкл.", "Отключает все игровые тени"),
            ("postfx", "Пост-обработка вкл.",
             "Цветовые фильтры; выкл. — чуть быстрее и без бага тёмного экрана"),
        ]:
            var = tk.BooleanVar(value=True)
            ttk.Checkbutton(perf, text=title, variable=var,
                            command=self._on_flag).pack(anchor="w", padx=10, pady=2)
            ttk.Label(perf, text=hint, style="Dim.TLabel",
                      wraplength=330).pack(anchor="w", padx=24)
            self.flags[key] = var

        # Отклик и оверлей — не зависят от пресета, поэтому без _on_flag.
        self.stable_input_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(perf, text="Ровный отклик (без дрожания)",
                        variable=self.stable_input_var).pack(
            anchor="w", padx=10, pady=(10, 2))
        ttk.Label(
            perf,
            text="Убирает 14-мс «двойной кадр» движка: при лимите FPS "
                 "кадры идут ровно, отклик не дёргается",
            style="Dim.TLabel", wraplength=330,
        ).pack(anchor="w", padx=24)
        self.fps_overlay_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(perf, text="Показывать FPS и время кадра в игре",
                        variable=self.fps_overlay_var).pack(
            anchor="w", padx=10, pady=2)

        # Низкая задержка: vsync-off при капе (патч движка).
        self.low_latency_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(perf, text="Низкая задержка (vsync выкл. при капе)",
                        variable=self.low_latency_var).pack(
            anchor="w", padx=10, pady=(10, 2))
        ttk.Label(
            perf,
            text="Кадр не ждёт вертикальную синхронизацию — отклик "
                 "«рука → экран» короче (при включённом лимите FPS)",
            style="Dim.TLabel", wraplength=330,
        ).pack(anchor="w", padx=24)

        # Максимум CPU: приоритет, P-ядра, схема питания.
        self.cpu_boost_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(perf, text="🚀 Максимум CPU при запуске игры",
                        variable=self.cpu_boost_var).pack(
            anchor="w", padx=10, pady=(10, 2))
        ttk.Label(
            perf,
            text="Приоритет HIGH, привязка к производительным ядрам "
                 "(гибридные CPU) и схема питания; при выходе из игры "
                 "всё возвращается как было",
            style="Dim.TLabel", wraplength=330,
        ).pack(anchor="w", padx=24)

        # -- Правая колонка: красота --------------------------------------
        beauty = ttk.Labelframe(body, text="Красота")
        beauty.pack(side="left", fill="both", expand=True, padx=(6, 0))

        b_rows = [
            ("water_saturation", "Насыщенность воды", 0.5, 1.8, 0.05),
            ("night_glow", "Яркость ночных огней", 0.5, 2.0, 0.05),
        ]
        for key, title, lo, hi, resolution in b_rows:
            row = ttk.Frame(beauty)
            row.pack(fill="x", padx=8, pady=4)
            ttk.Label(row, text=title, width=24, anchor="w").pack(side="left")
            var = tk.DoubleVar(value=1.0)
            ttk.Scale(row, from_=lo, to=hi, variable=var, length=170,
                      command=lambda _v, k=key: self._on_slider(k)).pack(side="left", padx=4)
            value_lbl = ttk.Label(row, text="1.00", width=6, anchor="e")
            value_lbl.pack(side="left")
            self.sliders[key] = (var, value_lbl, resolution)

        color_row = ttk.Frame(beauty)
        color_row.pack(fill="x", padx=8, pady=6)
        ttk.Label(color_row, text="Оттенок неба:", width=24, anchor="w").pack(side="left")
        self.color_var = tk.StringVar(value="neutral")
        for value, title in (("warm", "Тёплый"), ("neutral", "Нейтральный"),
                             ("cold", "Холодный")):
            ttk.Radiobutton(color_row, text=title, value=value,
                            variable=self.color_var,
                            command=self._on_flag).pack(side="left", padx=3)

        fps_row = ttk.Frame(beauty)
        fps_row.pack(fill="x", padx=8, pady=6)
        ttk.Label(fps_row, text="Лимит FPS (SA-MP):", width=24, anchor="w").pack(side="left")
        self.fps_var = tk.StringVar(value="60")
        fps_values = [FPS_TITLES[k] for k in (30, 60, 100, 120, 0)]
        fps_box = ttk.Combobox(fps_row, textvariable=self.fps_var,
                               values=fps_values, state="readonly", width=18)
        fps_box.pack(side="left")
        fps_box.bind("<<ComboboxSelected>>", lambda e: self._on_flag())

        ttk.Label(
            beauty,
            text="Лимит FPS применяется в SA-MP (samp.cfg) и в игре "
                 "скриптом sampoptim.lua (кап + ровный отклик).\n"
                 "Остальные настройки тоже применяются в игре: меняете "
                 "ползунок — нажмите «Применить», игра подхватит конфиг "
                 "через пару секунд (без перезапуска).",
            style="Dim.TLabel", wraplength=380, justify="left",
        ).pack(anchor="w", padx=10, pady=10)

        # -- Кнопки --------------------------------------------------------
        actions = ttk.Frame(self.frame)
        actions.pack(fill="x", padx=12, pady=(4, 10))
        ttk.Button(actions, text="💾 Применить", style="Accent.TButton",
                   command=self.apply).pack(side="left")
        ttk.Button(actions, text="Установить скрипт оптимизации",
                   command=self.install_script).pack(side="left", padx=8)
        ttk.Button(actions, text="Сброс к сбалансированному",
                   command=self.reset_balanced).pack(side="left", padx=8)
        self.status = ttk.Label(actions, text="", style="Dim.TLabel")
        self.status.pack(side="right")

    # ------------------------------------------------------------ состояние

    def _preset_index(self, preset: str) -> int:
        for i, (key, _title) in enumerate(PRESET_TITLES):
            if key == preset:
                return i
        return 1

    def load_from_settings(self) -> None:
        """Читает настройки из стора и расставляет виджеты."""
        opt = self.app.store.settings.optimize
        self._updating = True
        try:
            for key, (var, label, _resolution) in self.sliders.items():
                value = float(getattr(opt, key))
                var.set(value)
                label.configure(text=f"{value:.2f}")
            self.flags["particles"].set(bool(opt.particles))
            self.flags["shadows"].set(bool(opt.shadows))
            self.flags["postfx"].set(bool(opt.postfx))
            self.color_var.set(opt.color_filter)
            self.stable_input_var.set(bool(opt.stable_input))
            self.fps_overlay_var.set(bool(opt.fps_overlay))
            self.low_latency_var.set(bool(opt.low_latency))
            self.cpu_boost_var.set(bool(opt.cpu_boost))
            self.fps_var.set(FPS_TITLES.get(int(opt.fps_limit), "60"))
            idx = self._preset_index(opt.preset)
            self.preset_var.set(PRESET_TITLES[idx][1])
        finally:
            self._updating = False

    def _collect(self) -> OptimizeSettings:
        opt = self.app.store.settings.optimize
        for key, (var, _label, _res) in self.sliders.items():
            setattr(opt, key, float(var.get()))
        opt.particles = bool(self.flags["particles"].get())
        opt.shadows = bool(self.flags["shadows"].get())
        opt.postfx = bool(self.flags["postfx"].get())
        opt.color_filter = self.color_var.get()
        opt.stable_input = bool(self.stable_input_var.get())
        opt.fps_overlay = bool(self.fps_overlay_var.get())
        opt.low_latency = bool(self.low_latency_var.get())
        opt.cpu_boost = bool(self.cpu_boost_var.get())
        fps_text = self.fps_var.get()
        for value, title in FPS_TITLES.items():
            if title == fps_text:
                opt.fps_limit = value
                break
        preset_key = "custom"
        for key, title in PRESET_TITLES:
            if title == self.preset_var.get():
                preset_key = key
                break
        opt.preset = preset_key
        return opt.validate()

    def _refresh_labels(self) -> None:
        for _key, (var, label, _res) in self.sliders.items():
            label.configure(text=f"{float(var.get()):.2f}")

    def _on_slider(self, _key: str) -> None:
        if self._updating:
            return
        self._refresh_labels()
        self.preset_var.set(PRESET_TITLES[3][1])  # «Свой набор»

    def _on_flag(self) -> None:
        if self._updating:
            return
        self.preset_var.set(PRESET_TITLES[3][1])

    def apply_preset(self) -> None:
        title = self.preset_var.get()
        preset_key = None
        for key, t in PRESET_TITLES:
            if t == title:
                preset_key = key
                break
        if preset_key is None or preset_key == "custom":
            return
        preset = PRESETS[preset_key]
        self._updating = True
        try:
            for key in ("far_clip", "fog_start", "clouds"):
                var, label, _ = self.sliders[key]
                var.set(preset[key])
                label.configure(text=f"{preset[key]:.2f}")
            self.flags["particles"].set(bool(preset["particles"]))
            self.flags["shadows"].set(bool(preset["shadows"]))
            self.flags["postfx"].set(bool(preset["postfx"]))
            self.fps_var.set(FPS_TITLES.get(int(preset["fps_limit"]), "60"))
        finally:
            self._updating = False
        self.status.configure(text=f"Пресет «{title}» загружен — нажмите «Применить»")

    def reset_balanced(self) -> None:
        self.preset_var.set(PRESET_TITLES[1][1])
        self.apply_preset()

    # ------------------------------------------------------------- применение

    def apply(self) -> None:
        opt = self._collect()
        settings = self.app.store.settings
        settings.optimize = opt
        self.app.save_settings()
        self._updating = True
        self.load_from_settings()
        self._updating = False

        game_dir = self.app.game_dir()
        if game_dir is None:
            self.status.configure(
                text="Сохранено. Укажите путь к GTA SA для записи конфига в игру.")
            self.app.set_status("Настройки сохранены (путь к игре не задан)")
            return

        from ..optimizer import apply_all

        def work() -> dict:
            return apply_all(game_dir, opt)

        def done(report: dict) -> None:
            parts = []
            parts.append("конфиг для игры записан" if report.get("config") else "конфиг не записан")
            if report.get("fps_cfg"):
                parts.append("samp.cfg обновлён")
            elif opt.fps_limit:
                parts.append("samp.cfg не найден (лимит FPS применится после установки SA-MP)")
            if report.get("script"):
                parts.append("sampoptim.lua на месте")
            else:
                parts.append("sampoptim.lua не установлен — нажмите «Установить скрипт»")
            text = "✓ " + "; ".join(parts)
            self.status.configure(text=text)
            self.app.set_status(text)

        def error(exc: BaseException) -> None:
            self.status.configure(text=f"Ошибка: {exc}")
            self.app.set_status(f"Ошибка применения: {exc}")

        self.app.runner.submit(work, on_done=done, on_error=error, name="optimize")

    def install_script(self) -> None:
        game_dir = self.app.game_dir()
        if game_dir is None:
            self.app.set_status("Укажите путь к GTA SA в настройках")
            return
        if not is_game_dir(game_dir):
            self.app.set_status("Каталог не похож на GTA SA + SA-MP")
            return
        if not optimizer_script_path(game_dir).parent.exists():
            self.app.set_status("Сначала установите MoonLoader на вкладке «Моды»")
            return
        manager_mods = self.app.mods_tab
        if manager_mods is not None:
            # Ставим компонент sampoptim через общий менеджер.
            self.app.catalog.component("sampoptim")
            manager_mods.comp_tree.selection_set("sampoptim")
            manager_mods.install_selected_component()
        else:
            self.app.set_status("Вкладка модов недоступна")

    def status_from_disk(self) -> str:
        game_dir = self.app.game_dir()
        if game_dir is None:
            return "Путь к игре не задан"
        cfg = optimizer_config_path(game_dir)
        script = optimizer_script_path(game_dir)
        return (f"конфиг: {'есть' if cfg.is_file() else 'нет'}; "
                f"скрипт: {'есть' if script.is_file() else 'нет'}")
