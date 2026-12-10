"""Тёмная тема для ttk (без внешних зависимостей)."""

from __future__ import annotations

from typing import Any

BG = "#1b1e26"
BG_ALT = "#232733"
FG = "#e6e8ef"
FG_DIM = "#9aa0b4"
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6ba1ff"
OK = "#3ecf8e"
WARN = "#f5b445"
ERR = "#ff6b6b"
BORDER = "#333848"
ENTRY_BG = "#14161d"
SELECT_BG = "#2d4a80"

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

    m(".", background=BG, foreground=FG, fieldbackground=ENTRY_BG,
      bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
      troughcolor=BG_ALT, selectbackground=SELECT_BG, selectforeground=FG,
      font=(FONT_FAMILY, 10))
    m("TFrame", background=BG)
    m("Alt.TFrame", background=BG_ALT)
    m("TLabel", background=BG, foreground=FG, font=(FONT_FAMILY, 10))
    m("Dim.TLabel", background=BG, foreground=FG_DIM, font=(FONT_FAMILY, 9))
    m("Title.TLabel", background=BG, foreground=FG, font=(FONT_FAMILY, 14, "bold"))
    m("Ok.TLabel", background=BG, foreground=OK, font=(FONT_FAMILY, 9))
    m("TCheckbutton", background=BG, foreground=FG, focuscolor=BG,
      font=(FONT_FAMILY, 10))
    m("TRadiobutton", background=BG, foreground=FG, focuscolor=BG,
      font=(FONT_FAMILY, 10))
    m("TButton", background=BG_ALT, foreground=FG, borderwidth=1,
      focusthickness=1, focuscolor=ACCENT, padding=(10, 5),
      font=(FONT_FAMILY, 10))
    m("Accent.TButton", background=ACCENT, foreground="#ffffff", borderwidth=0,
      padding=(12, 6), font=(FONT_FAMILY, 10, "bold"))
    m("Danger.TButton", background="#5a2530", foreground="#ffb3b3",
      borderwidth=1, padding=(10, 5), font=(FONT_FAMILY, 10))
    m("TNotebook", background=BG, borderwidth=0)
    m("TNotebook.Tab", background=BG_ALT, foreground=FG_DIM, padding=(14, 7),
      font=(FONT_FAMILY, 10))
    try:
        style.map("TNotebook.Tab",
                  background=[("selected", BG)],
                  foreground=[("selected", ACCENT_HOVER)])
        style.map("TButton",
                  background=[("active", ACCENT_HOVER)],
                  foreground=[("active", "#ffffff")])
        style.map("Accent.TButton",
                  background=[("active", ACCENT_HOVER)])
        style.map("TCheckbutton", background=[("active", BG)])
        style.map("TRadiobutton", background=[("active", BG)])
    except Exception:
        pass

    m("Treeview", background=ENTRY_BG, foreground=FG, fieldbackground=ENTRY_BG,
      borderwidth=0, font=(FONT_FAMILY, 10), rowheight=24)
    m("Treeview.Heading", background=BG_ALT, foreground=FG, relief="flat",
      font=(FONT_FAMILY, 9, "bold"))
    try:
        style.map("Treeview", background=[("selected", SELECT_BG)],
                  foreground=[("selected", FG)])
        style.map("Treeview.Heading", background=[("active", ACCENT)])
    except Exception:
        pass

    m("Horizontal.TProgressbar", background=ACCENT, troughcolor=BG_ALT,
      bordercolor=BG_ALT, lightcolor=ACCENT, darkcolor=ACCENT)
    m("Horizontal.TScale", background=BG, troughcolor=BG_ALT,
      bordercolor=BG, lightcolor=ACCENT, darkcolor=ACCENT)
    m("TCombobox", fieldbackground=ENTRY_BG, background=BG_ALT,
      foreground=FG, arrowcolor=FG)
    try:
        style.map("TCombobox",
                  fieldbackground=[("readonly", ENTRY_BG)],
                  foreground=[("readonly", FG)],
                  selectbackground=[("readonly", ENTRY_BG)],
                  selectforeground=[("readonly", FG)])
    except Exception:
        pass
    m("TEntry", fieldbackground=ENTRY_BG, foreground=FG, insertcolor=FG,
      bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    m("Vertical.TScrollbar", background=BG_ALT, troughcolor=BG,
      bordercolor=BG, arrowcolor=FG)
    m("Horizontal.TScrollbar", background=BG_ALT, troughcolor=BG,
      bordercolor=BG, arrowcolor=FG)
    m("TLabelframe", background=BG, foreground=FG, bordercolor=BORDER)
    m("TLabelframe.Label", background=BG, foreground=FG_DIM,
      font=(FONT_FAMILY, 9, "bold"))
