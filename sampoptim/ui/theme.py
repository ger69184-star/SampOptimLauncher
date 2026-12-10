"""Тёмная тема для ttk (без внешних зависимостей).

Палитра и стили: акцентная подсветка активной вкладки, полосатые строки
в таблицах (теги odd/even), разделители, «призрачные» кнопки для
быстрого входа.
"""

from __future__ import annotations

from typing import Any

BG = "#171a21"
BG_ALT = "#20242f"
PANEL = "#1b1f29"
FG = "#e8eaf2"
FG_DIM = "#9aa0b4"
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6ba1ff"
ACCENT_SOFT = "#243b63"
OK = "#3ecf8e"
WARN = "#f5b445"
ERR = "#ff6b6b"
BORDER = "#333a4d"
ENTRY_BG = "#13151c"
SELECT_BG = "#2d4a80"
ROW_EVEN = "#161922"
ROW_ODD = "#1b1f29"

FONT_FAMILY = "Segoe UI"
FONT_MONO = "Consolas"


def apply_theme(style: Any) -> None:
    """Применяет тёмную тему к ttk.Style."""

    try:
        style.theme_use("clam")
    except Exception:
        pass

    def m(name: str, **kw: Any) -> None:
        try:
            style.configure(name, **kw)
        except Exception:
            pass

    def mp(name: str, **kw: Any) -> None:
        try:
            style.map(name, **kw)
        except Exception:
            pass

    m(".", background=BG, foreground=FG, fieldbackground=ENTRY_BG,
      bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
      troughcolor=BG_ALT, selectbackground=SELECT_BG, selectforeground=FG,
      font=(FONT_FAMILY, 10))
    m("TFrame", background=BG)
    m("Alt.TFrame", background=BG_ALT)
    m("Header.TFrame", background=PANEL)
    m("TLabel", background=BG, foreground=FG, font=(FONT_FAMILY, 10))
    m("Dim.TLabel", background=BG, foreground=FG_DIM, font=(FONT_FAMILY, 9))
    m("Title.TLabel", background=PANEL, foreground=FG,
      font=(FONT_FAMILY, 15, "bold"))
    m("Subtitle.TLabel", background=PANEL, foreground=FG_DIM,
      font=(FONT_FAMILY, 9))
    m("Section.TLabel", background=BG, foreground=ACCENT_HOVER,
      font=(FONT_FAMILY, 10, "bold"))
    m("Ok.TLabel", background=BG, foreground=OK, font=(FONT_FAMILY, 9))
    m("Err.TLabel", background=BG, foreground=ERR, font=(FONT_FAMILY, 9))
    m("TCheckbutton", background=BG, foreground=FG, focuscolor=BG,
      font=(FONT_FAMILY, 10))
    m("TRadiobutton", background=BG, foreground=FG, focuscolor=BG,
      font=(FONT_FAMILY, 10))
    m("TButton", background=BG_ALT, foreground=FG, borderwidth=1,
      focusthickness=1, focuscolor=ACCENT, padding=(10, 5),
      font=(FONT_FAMILY, 10))
    m("Accent.TButton", background=ACCENT, foreground="#ffffff", borderwidth=0,
      padding=(14, 6), font=(FONT_FAMILY, 10, "bold"))
    m("Ghost.TButton", background=BG, foreground=ACCENT_HOVER, borderwidth=0,
      padding=(8, 3), font=(FONT_FAMILY, 9))
    m("Danger.TButton", background="#5a2530", foreground="#ffb3b3",
      borderwidth=1, padding=(10, 5), font=(FONT_FAMILY, 10))
    m("TNotebook", background=BG, borderwidth=0)
    m("TNotebook.Tab", background=BG_ALT, foreground=FG_DIM, padding=(16, 8),
      font=(FONT_FAMILY, 10))
    mp("TNotebook.Tab",
       background=[("selected", BG)],
       foreground=[("selected", "#ffffff")],
       bordercolor=[("selected", ACCENT)],
       lightcolor=[("selected", ACCENT)],
       darkcolor=[("selected", ACCENT)])
    mp("TButton",
       background=[("active", ACCENT_HOVER), ("disabled", BG_ALT)],
       foreground=[("active", "#ffffff"), ("disabled", "#666d80")])
    mp("Accent.TButton",
       background=[("active", ACCENT_HOVER), ("disabled", ACCENT_SOFT)],
       foreground=[("active", "#ffffff"), ("disabled", "#8fa5c8")])
    mp("Ghost.TButton", background=[("active", BG_ALT)],
       foreground=[("active", "#ffffff")])
    mp("TCheckbutton", background=[("active", BG)])
    mp("TRadiobutton", background=[("active", BG)])

    m("Treeview", background=ENTRY_BG, foreground=FG, fieldbackground=ENTRY_BG,
      borderwidth=0, font=(FONT_FAMILY, 10), rowheight=25)
    m("Treeview.Heading", background=BG_ALT, foreground=FG, relief="flat",
      font=(FONT_FAMILY, 9, "bold"))
    mp("Treeview",
       background=[("selected", SELECT_BG)],
       foreground=[("selected", FG)])
    mp("Treeview.Heading", background=[("active", ACCENT_SOFT)])

    m("Horizontal.TProgressbar", background=ACCENT, troughcolor=BG_ALT,
      bordercolor=BG_ALT, lightcolor=ACCENT, darkcolor=ACCENT)
    m("Horizontal.TScale", background=BG, troughcolor=BG_ALT,
      bordercolor=BG, lightcolor=ACCENT, darkcolor=ACCENT)
    m("TCombobox", fieldbackground=ENTRY_BG, background=BG_ALT,
      foreground=FG, arrowcolor=FG)
    mp("TCombobox",
       fieldbackground=[("readonly", ENTRY_BG)],
       foreground=[("readonly", FG)],
       selectbackground=[("readonly", ENTRY_BG)],
       selectforeground=[("readonly", FG)])
    m("TEntry", fieldbackground=ENTRY_BG, foreground=FG, insertcolor=FG,
      bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    m("Vertical.TScrollbar", background=BG_ALT, troughcolor=BG,
      bordercolor=BG, arrowcolor=FG)
    m("Horizontal.TScrollbar", background=BG_ALT, troughcolor=BG,
      bordercolor=BG, arrowcolor=FG)
    m("TLabelframe", background=BG, foreground=FG, bordercolor=BORDER)
    m("TLabelframe.Label", background=BG, foreground=ACCENT_HOVER,
      font=(FONT_FAMILY, 9, "bold"))
    m("TSeparator", background=BORDER)
    m("TMenubutton", background=BG_ALT, foreground=FG, borderwidth=1,
      padding=(8, 4), font=(FONT_FAMILY, 10))


def stripe_tree(tree: Any) -> None:
    """Включает полосатые строки для дерева (теги odd/even)."""
    try:
        tree.tag_configure("odd", background=ROW_ODD)
        tree.tag_configure("even", background=ROW_EVEN)
    except Exception:
        pass


def row_tag(index: int) -> str:
    """Тег строки для полосатости (0-based)."""
    return "odd" if index % 2 else "even"
