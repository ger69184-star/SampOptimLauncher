"""Строгая заглушка tkinter/ttk для headless-тестов интерфейса.

Заглушки намеренно НЕ содержат «магических» атрибутов: обращение к
несуществующему методу/виджету падает с AttributeError, поэтому тесты
ловят опечатки в коде UI так же, как это сделал бы реальный tkinter.
"""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType
from typing import Any

# ---------------------------------------------------------------------------
# Переменные
# ---------------------------------------------------------------------------

class _Var:
    def __init__(self, master: Any = None, value: Any = None, **_kw: Any) -> None:
        self._value = value
        self._traces: list[Callable[..., None]] = []

    def get(self) -> Any:
        return self._value

    def set(self, value: Any) -> None:
        self._value = value
        for cb in list(self._traces):
            cb("", "", "write")

    def trace_add(self, _what: str, callback: Callable[..., None]) -> None:
        self._traces.append(callback)

    def trace(self, _mode: str, callback: Callable[..., None]) -> None:
        self._traces.append(callback)


class StringVar(_Var):
    def __init__(self, master: Any = None, value: str = "", **kw: Any) -> None:
        super().__init__(master, value, **kw)

    def get(self) -> str:
        return "" if self._value is None else str(self._value)


class BooleanVar(_Var):
    def __init__(self, master: Any = None, value: bool = False, **kw: Any) -> None:
        super().__init__(master, bool(value), **kw)

    def get(self) -> bool:
        return bool(self._value)


class IntVar(_Var):
    def __init__(self, master: Any = None, value: int = 0, **kw: Any) -> None:
        super().__init__(master, int(value), **kw)

    def get(self) -> int:
        try:
            return int(self._value)
        except (TypeError, ValueError):
            return 0


class DoubleVar(_Var):
    def __init__(self, master: Any = None, value: float = 0.0, **kw: Any) -> None:
        super().__init__(master, float(value), **kw)

    def get(self) -> float:
        try:
            return float(self._value)
        except (TypeError, ValueError):
            return 0.0


# ---------------------------------------------------------------------------
# Виджеты
# ---------------------------------------------------------------------------

class _Widget:
    def __init__(self, master: Any = None, **kw: Any) -> None:
        self.master = master
        self.kw = dict(kw)
        self._bindings: list[tuple] = []
        self._destroyed = False

    def pack(self, **_kw: Any) -> None:
        pass

    def grid(self, **_kw: Any) -> None:
        pass

    def place(self, **_kw: Any) -> None:
        pass

    def pack_forget(self) -> None:
        pass

    def grid_forget(self) -> None:
        pass

    def configure(self, **kw: Any) -> None:
        self.kw.update(kw)

    config = configure

    def cget(self, key: str) -> Any:
        return self.kw.get(key)

    def bind(self, sequence: str, callback: Callable[..., None] | None = None,
             **_kw: Any) -> None:
        self._bindings.append((sequence, callback))

    def unbind(self, sequence: str) -> None:
        self._bindings = [b for b in self._bindings if b[0] != sequence]

    def destroy(self) -> None:
        self._destroyed = True

    def winfo_children(self) -> list:
        return []

    def winfo_exists(self) -> bool:
        return not self._destroyed

    def focus(self) -> None:
        pass

    def focus_set(self) -> None:
        pass

    # Вызов обработчиков привязок — для тестов.
    def fire(self, sequence: str) -> None:
        for seq, cb in self._bindings:
            if seq == sequence and cb is not None:
                cb(_FakeEvent())


class _FakeEvent:
    def __init__(self) -> None:
        self.widget = None
        self.keysym = ""
        self.char = ""


class Frame(_Widget):
    pass


class Labelframe(_Widget):
    pass


class Label(_Widget):
    pass


class Button(_Widget):
    pass


class Checkbutton(_Widget):
    def invoke(self) -> None:
        cb = self.kw.get("command")
        if cb:
            cb()


class Radiobutton(_Widget):
    def invoke(self) -> None:
        cb = self.kw.get("command")
        if cb:
            cb()


class Entry(_Widget):
    def delete(self, _first: Any, _last: Any = None) -> None:
        pass

    def insert(self, _index: Any, text: str) -> None:
        pass

    def get(self) -> str:
        var = self.kw.get("textvariable")
        return var.get() if var is not None else ""


class Text(_Widget):
    def __init__(self, master: Any = None, **kw: Any) -> None:
        super().__init__(master, **kw)
        self._content = ""

    def insert(self, _index: Any, text: str) -> None:
        self._content += text

    def delete(self, _first: Any, _last: Any = None) -> None:
        self._content = ""

    def get(self, _first: Any = None, _last: Any = None) -> str:
        return self._content

    def see(self, _index: Any) -> None:
        pass


class Combobox(_Widget):
    def set(self, value: str) -> None:
        var = self.kw.get("textvariable")
        if var is not None:
            var.set(value)

    def get(self) -> str:
        var = self.kw.get("textvariable")
        return var.get() if var is not None else ""


class Spinbox(_Widget):
    def get(self) -> str:
        var = self.kw.get("textvariable")
        return str(var.get()) if var is not None else ""


class Scale(_Widget):
    pass


class Progressbar(_Widget):
    def start(self, _interval: int = 50) -> None:
        pass

    def stop(self) -> None:
        pass


class Scrollbar(_Widget):
    def set(self, *_args: Any) -> None:
        pass


class Treeview(_Widget):
    def __init__(self, master: Any = None, **kw: Any) -> None:
        super().__init__(master, **kw)
        self._columns: dict[str, dict] = {}
        self._headings: dict[str, dict] = {}
        self._items: dict[str, dict] = {}
        self._order: list[str] = []
        self._selection: tuple[str, ...] = ()
        self._counter = 0

    def heading(self, column: str, option: Any = None, **kw: Any) -> Any:
        if kw:
            # Как в реальном tkinter: обновляем только переданные опции.
            self._headings.setdefault(column, {}).update(kw)
            return None
        current = self._headings.get(column, {})
        if option is not None:
            return current.get(option)
        return dict(current)

    def column(self, column: str, **kw: Any) -> Any:
        if kw:
            self._columns[column] = kw
        return None

    def insert(self, parent: str, index: Any, iid: str | None = None,
               values: Any = None, **kw: Any) -> str:
        if iid is None:
            self._counter += 1
            iid = f"IID{self._counter}"
        if iid in self._items:
            raise KeyError(f"дублирующийся iid в Treeview: {iid}")
        self._items[iid] = {"values": values, "kw": kw, "parent": parent}
        if index in ("end", None):
            self._order.append(iid)
        else:
            self._order.insert(0, iid)
        if iid not in self._selection and not self._selection:
            pass
        return iid

    def delete(self, *iids: str) -> None:
        for iid in iids:
            self._items.pop(iid, None)
            if iid in self._order:
                self._order.remove(iid)
        self._selection = tuple(s for s in self._selection if s in self._items)

    def get_children(self, _item: str | None = None) -> tuple[str, ...]:
        return tuple(self._order)

    def selection(self) -> tuple[str, ...]:
        return self._selection

    def selection_set(self, iid: str) -> None:
        if iid not in self._items:
            raise KeyError(f"selection_set на несуществующий iid: {iid}")
        self._selection = (iid,)

    def selection_clear(self) -> None:
        self._selection = ()

    def exists(self, iid: str) -> bool:
        return iid in self._items

    def item(self, iid: str, option: str | None = None, **kw: Any) -> Any:
        if iid not in self._items:
            raise KeyError(iid)
        if option is not None:
            return self._items[iid].get(option)
        if kw:
            self._items[iid]["kw"].update(kw)
            if "values" in kw:
                self._items[iid]["values"] = kw["values"]
        return self._items[iid]

    def yview(self, *_args: Any) -> None:
        pass

    def yview_moveto(self, _fraction: float) -> None:
        pass


class Notebook(_Widget):
    def __init__(self, master: Any = None, **kw: Any) -> None:
        super().__init__(master, **kw)
        self._tabs: list[tuple[Any, str]] = []
        self._current: Any = None

    def add(self, child: Any, **kw: Any) -> None:
        self._tabs.append((child, str(kw.get("text", ""))))

    def forget(self, child: Any) -> None:
        self._tabs = [t for t in self._tabs if t[0] is not child]

    def select(self, tab: Any = None) -> None:
        if tab is None:
            return
        if isinstance(tab, int):
            self._current = self._tabs[tab][0]
        else:
            self._current = tab

    def tabs(self) -> list:
        return [t[0] for t in self._tabs]

    def index(self, tab: Any) -> int:
        for i, (child, _t) in enumerate(self._tabs):
            if child is tab or i == tab:
                return i
        raise KeyError(tab)

    def tab(self, tab: Any, option: Any = None, **kw: Any) -> Any:
        """Как ttk.Notebook.tab: сеттер с kwargs, геттер без них/с option."""
        idx = self.index(tab)
        child, text = self._tabs[idx]
        if kw:
            self._tabs[idx] = (child, str(kw.get("text", text)))
            return None
        if option is not None:
            return text if option == "text" else None
        return {"text": text}


class Style:
    def __init__(self, master: Any = None) -> None:
        self.master = master
        self.configured: dict[str, dict] = {}
        self.mapped: dict[str, dict] = {}
        self.theme: str | None = None

    def theme_use(self, name: str | None = None) -> str | None:
        if name is None:
            return self.theme
        self.theme = name
        return name

    def configure(self, name: str, **kw: Any) -> None:
        self.configured.setdefault(name, {}).update(kw)

    def map(self, name: str, **kw: Any) -> None:
        self.mapped.setdefault(name, {}).update(kw)


# ---------------------------------------------------------------------------
# Корневое окно
# ---------------------------------------------------------------------------

class StubRoot:
    """Замена tkinter.Tk в тестах."""

    def __init__(self) -> None:
        self._state = "normal"
        self._after: list[tuple[int, Callable[[], None]]] = []
        self._after_counter = 0
        self._after_ids: dict[str, tuple[int, Callable[[], None]]] = {}
        self._protocols: dict[str, Callable[[], None]] = {}
        self._destroyed = False
        self.kw: dict[str, Any] = {}
        self.title_text = ""

    # окно
    def title(self, text: str | None = None) -> str:
        if text is not None:
            self.title_text = text
        return self.title_text

    def geometry(self, _g: str | None = None) -> str:
        return "1020x680"

    def minsize(self, *_a: Any) -> None:
        pass

    def configure(self, **kw: Any) -> None:
        self.kw.update(kw)

    def protocol(self, name: str, callback: Callable[[], None]) -> None:
        self._protocols[name] = callback

    def state(self, value: str | None = None) -> str:
        if value is not None:
            self._state = value
        return self._state

    def withdraw(self) -> None:
        self._state = "withdrawn"

    def deiconify(self) -> None:
        self._state = "normal"

    def iconify(self) -> None:
        self._state = "iconic"

    def lift(self) -> None:
        pass

    def attributes(self, *_a: Any, **_kw: Any) -> None:
        pass

    def focus_force(self) -> None:
        pass

    def after(self, ms: int, callback: Callable[[], None]) -> str:
        self._after_counter += 1
        aid = f"after#{self._after_counter}"
        entry = (ms, callback)
        self._after.append(entry)
        self._after_ids[aid] = entry
        return aid

    def after_cancel(self, aid: str) -> None:
        entry = self._after_ids.pop(aid, None)
        if entry is not None:
            try:
                self._after.remove(entry)
            except ValueError:
                pass

    def destroy(self) -> None:
        self._destroyed = True

    def quit(self) -> None:
        pass

    def mainloop(self, *_a: Any) -> None:
        pass

    # тестовый хелпер: выполнить n отложенных колбэков
    def run_after(self, n: int = 10) -> int:
        done = 0
        while self._after and done < n:
            _ms, cb = self._after.pop(0)
            cb()
            done += 1
        return done


# ---------------------------------------------------------------------------
# Модули tkinter / tkinter.ttk
# ---------------------------------------------------------------------------

def make_tk_module() -> ModuleType:
    mod = ModuleType("tkinter")
    mod.StringVar = StringVar          # type: ignore[attr-defined]
    mod.BooleanVar = BooleanVar        # type: ignore[attr-defined]
    mod.IntVar = IntVar                # type: ignore[attr-defined]
    mod.DoubleVar = DoubleVar          # type: ignore[attr-defined]
    mod.Tk = StubRoot                  # type: ignore[attr-defined]
    mod.Widget = _Widget               # type: ignore[attr-defined]
    mod.Frame = Frame                  # type: ignore[attr-defined]
    mod.Label = Label                  # type: ignore[attr-defined]
    mod.Button = Button                # type: ignore[attr-defined]
    mod.Entry = Entry                  # type: ignore[attr-defined]
    mod.Text = Text                    # type: ignore[attr-defined]
    mod.END = "end"                    # type: ignore[attr-defined]
    mod.tcl = None                     # type: ignore[attr-defined]
    return mod


def make_ttk_module() -> ModuleType:
    mod = ModuleType("tkinter.ttk")
    mod.Frame = Frame                  # type: ignore[attr-defined]
    mod.Labelframe = Labelframe        # type: ignore[attr-defined]
    mod.Label = Label                  # type: ignore[attr-defined]
    mod.Button = Button                # type: ignore[attr-defined]
    mod.Checkbutton = Checkbutton      # type: ignore[attr-defined]
    mod.Radiobutton = Radiobutton      # type: ignore[attr-defined]
    mod.Entry = Entry                  # type: ignore[attr-defined]
    mod.Combobox = Combobox            # type: ignore[attr-defined]
    mod.Spinbox = Spinbox              # type: ignore[attr-defined]
    mod.Scale = Scale                  # type: ignore[attr-defined]
    mod.Progressbar = Progressbar      # type: ignore[attr-defined]
    mod.Scrollbar = Scrollbar          # type: ignore[attr-defined]
    mod.Treeview = Treeview            # type: ignore[attr-defined]
    mod.Notebook = Notebook            # type: ignore[attr-defined]
    mod.Style = Style                  # type: ignore[attr-defined]
    return mod


class FakeDialogs:
    """Диалоги с предсказуемыми ответами для тестов."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.errors: list[tuple[str, str]] = []
        self.infos: list[tuple[str, str]] = []
        self.string_response: str | None = "127.0.0.1:7777"
        self.yes_no_response: bool = True
        self.directory_response: str | None = None
        self.text_response: str | None = None
        self.open_file_response: str | None = None
        self.save_file_response: str | None = None

    def ask_string(self, title: str, prompt: str, initialvalue: str = "") -> str | None:
        self.asked.append((title, prompt))
        return self.string_response

    def ask_yes_no(self, title: str, message: str) -> bool:
        self.asked.append((title, message))
        return self.yes_no_response

    def show_error(self, title: str, message: str) -> None:
        self.errors.append((title, message))

    def show_info(self, title: str, message: str) -> None:
        self.infos.append((title, message))

    def ask_directory(self, title: str) -> str | None:
        self.asked.append((title, ""))
        return self.directory_response

    def ask_text(self, title: str, prompt: str, initial: str = "") -> str | None:
        self.asked.append((title, prompt))
        return self.text_response

    def ask_open_file(self, title: str, filetypes=None) -> str | None:
        self.asked.append((title, ""))
        return self.open_file_response

    def ask_save_file(self, title: str, defaultextension: str = ".json",
                      initialfile: str = "") -> str | None:
        self.asked.append((title, ""))
        return self.save_file_response
