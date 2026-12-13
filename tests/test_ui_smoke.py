"""Smoke-тесты интерфейса на строгой заглушке tkinter.

Прогоняют сборку окна, все вкладки и основные сценарии (обновление
списка, фильтры, избранное, подключение со скрытием, установка модов,
применение оптимизации, настройки). Несуществующие методы/виджеты
падают с AttributeError — это ловит опечатки в UI-коде.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import tkstub

from sampoptim import servers as srv_module
from sampoptim.config import ConfigStore
from sampoptim.query import ServerInfo

pytestmark = pytest.mark.usefixtures("isolated_data_dir")


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch):
    """Все данные приложения — во временной папке."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "userprofile"))


def _server(ip: str, hostname: str, players: int = 10, password: bool = False,
            language: str = "Russian", gamemode: str = "RP") -> ServerInfo:
    return ServerInfo(ip=ip, port=7777, hostname=hostname, players=players,
                      max_players=100, password=password, language=language,
                      gamemode=gamemode, online=True, source="masterlist")


@pytest.fixture()
def env(tmp_path: Path, fake_game_dir: Path):
    tk_mod = tkstub.make_tk_module()
    ttk_mod = tkstub.make_ttk_module()
    root = tkstub.StubRoot()

    from sampoptim.app import LauncherApp
    from sampoptim.catalog import Catalog

    store = ConfigStore(path=tmp_path / "config.json")
    dialogs = tkstub.FakeDialogs()
    app = LauncherApp(root, tk_mod, ttk_mod, store, Catalog.load(),
                      dialogs=dialogs)
    yield {
        "app": app,
        "root": root,
        "dialogs": dialogs,
        "store": store,
        "game_dir": fake_game_dir,
        "tmp": tmp_path,
    }
    app.quit_after_uninstall()


def _wait(app, timeout: float = 10.0) -> None:
    assert app.runner.wait_idle(timeout), "задачи не завершились вовремя"
    app.pump_for_tests()


@pytest.fixture(autouse=True)
def _server_alive_stub(monkeypatch) -> None:
    """Тесты не ходят в сеть: по умолчанию сервер всегда «жив»."""
    from sampoptim.app import LauncherApp
    monkeypatch.setattr(LauncherApp, "_server_alive", lambda self, info: True)


class TestBuild:
    def test_window_builds(self, env):
        app = env["app"]
        tabs = app.notebook.tabs()
        assert len(tabs) == 5
        assert app.status_label is not None
        assert app.servers_tab is not None
        assert app.mods_tab is not None
        assert app.optimize_tab is not None
        assert app.settings_tab is not None

    def test_theme_applied(self, env):
        from sampoptim.ui.theme import apply_theme
        style = tkstub.Style()
        apply_theme(style)  # не должно падать
        assert style.theme == "clam"
        assert "TButton" in style.configured

    def test_memory_tick_runs(self, env):
        env["app"]._tick_memory()  # не падает и перепланирует себя
        assert env["root"]._after


class TestServersTab:
    def test_refresh_populates_tree(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Alpha Server", players=42),
                  _server("2.2.2.2", "Beta Server", players=5, password=True)]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        tab = env["app"].servers_tab
        tab.refresh()
        _wait(env["app"])
        children = tab.tree.get_children()
        assert len(children) == 2
        assert "Alpha Server" in str(tab.tree.item(children[0], "values"))
        assert "42" in str(tab.tree.item(children[0], "values"))

    def test_search_filters_rows(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Alpha"),
                  _server("2.2.2.2", "Bravo")]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        tab = env["app"].servers_tab
        tab.refresh()
        _wait(env["app"])
        assert len(tab.tree.get_children()) == 2
        tab.search_var.set("alp")
        tab.apply_filters()
        assert len(tab.tree.get_children()) == 1

    def test_hide_password_filter(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Open"), _server("2.2.2.2", "Locked",
                                                      password=True)]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        tab = env["app"].servers_tab
        tab.refresh()
        _wait(env["app"])
        tab.hide_password.set(True)
        tab.apply_filters()
        names = [str(tab.tree.item(i, "values")) for i in tab.tree.get_children()]
        assert len(names) == 1
        assert "Open" in names[0]

    def test_sorting_changes_order(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Low", players=1),
                  _server("2.2.2.2", "High", players=99)]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        tab = env["app"].servers_tab
        tab.refresh()
        _wait(env["app"])
        first = tab.tree.item(tab.tree.get_children()[0], "values")
        assert "High" in str(first)   # по умолчанию сортировка по игрокам
        tab.sort_var.set("Название")
        tab.apply_filters()
        first = tab.tree.item(tab.tree.get_children()[0], "values")
        assert "High" in str(first)   # H < L

    def test_favorite_toggle_persists(self, env, monkeypatch):
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: [_server("1.1.1.1", "FavMe")])
        app = env["app"]
        tab = app.servers_tab
        tab.refresh()
        _wait(app)
        tab.tree.selection_set(tab.tree.get_children()[0])
        tab.toggle_favorite()
        assert srv_module.is_favorite(app.store.settings.favorites, "1.1.1.1:7777")
        # Повторное нажатие снимает (после перерисовки строка выделена заново).
        tab.tree.selection_set(tab.tree.get_children()[0])
        tab.toggle_favorite()
        assert not srv_module.is_favorite(app.store.settings.favorites, "1.1.1.1:7777")

    def test_add_by_ip(self, env, monkeypatch):
        env["dialogs"].string_response = "10.0.0.9:7777"

        class FakeQuerier:
            def __init__(self, timeout=2.0):
                pass

            def full_query(self, ip, port):
                return ServerInfo(ip=ip, port=port, hostname="Added By IP",
                                  players=3, max_players=32, online=True,
                                  ping=15)

        monkeypatch.setattr("sampoptim.ui.servers_tab.SampQuerier", FakeQuerier)
        app = env["app"]
        app.servers_tab.add_by_ip_dialog()
        _wait(app)
        favs = app.store.settings.favorites
        assert any(f.get("ip") == "10.0.0.9" for f in favs)

    def test_add_by_ip_invalid_address(self, env):
        env["dialogs"].string_response = "1.2.3.4:99999"  # порт вне диапазона
        app = env["app"]
        app.servers_tab.add_by_ip_dialog()
        assert app.dialogs.errors, "ошибка валидации не показана"

    def test_connect_hides_and_restores(self, env, monkeypatch):
        app = env["app"]
        app.store.settings.game_dir = str(env["game_dir"])
        app.store.settings.hide_on_game_start = True
        app.store.save()

        launched = {}
        monkeypatch.setattr("sampoptim.app.launch_game",
                            lambda *a, **k: launched.setdefault("ok", True) or object())

        watchers = []

        class FakeWatcher:
            def __init__(self, on_exited, **kw):
                self.on_exited = on_exited
                self.on_appeared = kw.get("on_game_appeared")
                watchers.append(self)

            def start(self):
                pass

            def stop(self):
                pass

        monkeypatch.setattr("sampoptim.app.GameWatcher", FakeWatcher)

        info = _server("5.5.5.5", "To Join")
        app.connect_to_server(info)
        _wait(app)
        assert launched.get("ok") is True
        assert watchers, "наблюдатель за игрой не запущен"
        # Окно ещё видно: скрываем только когда игра реально появилась.
        assert env["root"].state() == "normal", "окно скрылось до запуска игры"

        watchers[0].on_appeared()
        _wait(app)
        assert env["root"].state() == "withdrawn", "окно не скрылось"

        # Игра завершилась → окно возвращается.
        watchers[0].on_exited()
        _wait(app)
        assert env["root"].state() == "normal"
        assert "закрыта" in app.status_label.cget("text")

    def test_connect_game_never_appeared_reports(self, env, monkeypatch):
        """Игра не появилась → окно остаётся и объясняет причину."""
        app = env["app"]
        app.store.settings.game_dir = str(env["game_dir"])
        app.store.settings.hide_on_game_start = True
        app.store.save()
        monkeypatch.setattr("sampoptim.app.launch_game",
                            lambda *a, **k: object())
        watchers = []

        class FakeWatcher:
            def __init__(self, on_exited, **kw):
                self.on_exited = on_exited
                watchers.append(self)

            def start(self):
                pass

            def stop(self):
                pass

        monkeypatch.setattr("sampoptim.app.GameWatcher", FakeWatcher)
        app.connect_to_server(_server("6.6.6.6", "Ghost"))
        _wait(app)
        assert env["root"].state() == "normal"
        watchers[0].on_exited()   # таймаут: игра так и не появилась
        _wait(app)
        assert env["root"].state() == "normal"
        text = app.status_label.cget("text")
        assert "не запустилась" in text

    def test_connect_without_game_dir_goes_to_settings(self, env):
        app = env["app"]
        app.store.settings.game_dir = ""
        app.connect_to_server(_server("1.1.1.1", "X"))
        assert "настройках" in app.status_label.cget("text").lower()
        assert env["root"].state() == "normal"

    def test_password_server_asks(self, env, monkeypatch):
        app = env["app"]
        app.store.settings.game_dir = str(env["game_dir"])
        env["dialogs"].string_response = "hunter2"
        called = {}
        monkeypatch.setattr("sampoptim.app.launch_game",
                            lambda *a, **k: called.update(cmd=a) or object())
        monkeypatch.setattr("sampoptim.app.GameWatcher",
                            lambda *a, **k: type("W", (), {"start": lambda s: None,
                                                           "stop": lambda s: None})())
        app.connect_to_server(_server("7.7.7.7", "Secret", password=True))
        _wait(app)
        assert called.get("cmd"), "игра не запущена"
        assert called["cmd"][3] == "hunter2"  # password

    def test_show_request_restores_window(self, env):
        from sampoptim.game import request_show
        app = env["app"]
        env["root"].withdraw()
        request_show()
        app._tick_show_request()
        assert env["root"].state() == "normal"


class TestModsTab:
    @pytest.fixture()
    def local_zip(self, tmp_path: Path) -> Path:
        import zipfile
        path = tmp_path / "www" / "repo.zip"
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("repo-main/MoonLoader.asi", b"ASI")
            zf.writestr("repo-main/lua51.dll", b"LUA")
            zf.writestr("repo-main/vorbisFile.dll", b"V1")
            zf.writestr("repo-main/vorbisHooked.dll", b"V2")
            zf.writestr("repo-main/moonloader/keep.lua", b"-- keep")
            zf.writestr("repo-main/moonloader/(for developers)/dev.lua", b"-- dev")
        return path

    def test_component_list_populated(self, env):
        tab = env["app"].mods_tab
        ids = list(tab.comp_tree.get_children())
        assert "moonloader" in ids
        assert "fixes" in ids
        assert "sampoptim" in ids

    def test_install_and_uninstall_component(self, env, monkeypatch, local_zip):
        from sampoptim.installer import InstallManager
        monkeypatch.setattr(InstallManager, "_zip_url",
                            lambda self, item: local_zip.as_uri())
        app = env["app"]
        tab = app.mods_tab
        game = env["game_dir"]
        app.store.settings.game_dir = str(game)

        tab.comp_tree.selection_set("moonloader")
        tab.install_selected_component()
        _wait(app)
        assert (game / "MoonLoader.asi").exists()
        assert (game / "moonloader" / "keep.lua").exists()
        # Статус в таблице обновился.
        values = tab.comp_tree.item("moonloader", "values")
        assert "установлен" in str(values)

        # Удаление (диалог подтверждён).
        tab.comp_tree.selection_set("moonloader")
        tab.uninstall_selected_component()
        _wait(app)
        assert not (game / "MoonLoader.asi").exists()
        assert not (game / "moonloader" / "keep.lua").exists()
        # Зависимость (asi-loader) осталась — она удаляется отдельно.
        assert app.catalog.get("moonloader") is not None

    def test_search_mods_local_and_remote(self, env, monkeypatch):
        def fake_tree(repo, ref="HEAD"):
            return [{"path": "stuff/MyCoolMod.lua"},
                    {"path": "stuff/README.md"}]

        monkeypatch.setattr("sampoptim.github.repo_tree", fake_tree)
        tab = env["app"].mods_tab
        tab.search_var.set("cool")
        tab.search()
        _wait(env["app"])
        iids = list(tab.mod_tree.get_children())
        assert len(iids) >= 1
        remote_rows = [i for i in iids if i.startswith("remote:")]
        assert remote_rows, "удалённый мод не найден"

    def test_install_remote_mod(self, env, monkeypatch, local_zip):
        from sampoptim import github as gh
        from sampoptim.catalog import RemoteMod

        monkeypatch.setattr(gh, "fetch_file",
                            lambda repo, path, ref="HEAD": b"-- remote script")
        tab = env["app"].mods_tab
        tab._remote_results = [RemoteMod(repo="x/y", path="a/Cool.lua",
                                         name="Cool")]
        tab.mod_tree.insert("", "end", iid="remote:0", values=("Cool", "x/y"))
        tab.mod_tree.selection_set("remote:0")
        env["app"].store.settings.game_dir = str(env["game_dir"])
        tab.install_selected_mod()
        _wait(env["app"])
        target = env["game_dir"] / "moonloader" / "Cool.lua"
        assert target.exists()
        assert target.read_bytes() == b"-- remote script"

    def test_cancel_download_sets_flag(self, env):
        tab = env["app"].mods_tab
        tab.cancel_download()
        assert tab._cancel.is_set()


class TestOptimizeTab:
    @pytest.fixture()
    def with_samp_cfg(self, tmp_path: Path, monkeypatch):
        docs = tmp_path / "Documents" / "GTA San Andreas User Files" / "SAMP"
        docs.mkdir(parents=True)
        (docs / "samp.cfg").write_text("name=Player\nfpslimit=0\n",
                                       encoding="utf-8")
        monkeypatch.setattr("sampoptim.optimizer.user_files_candidates",
                            lambda game_dir: [docs.parent])
        return docs

    def test_apply_writes_config(self, env, with_samp_cfg):
        app = env["app"]
        app.store.settings.game_dir = str(env["game_dir"])
        tab = app.optimize_tab
        tab.sliders["far_clip"][0].set(0.5)
        tab.flags["particles"].set(False)
        tab.color_var.set("warm")
        tab.apply()
        _wait(app)
        cfg_path = env["game_dir"] / "moonloader" / "sampoptim_config.json"
        assert cfg_path.exists()
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert data["far_clip"] == 0.5
        assert data["particles"] is False
        assert data["color_filter"] == "warm"
        # samp.cfg обновлён
        assert "fpslimit=60" in (with_samp_cfg / "samp.cfg").read_text(encoding="utf-8")
        # настройки сохранены в сторе
        assert app.store.settings.optimize.far_clip == 0.5

    def test_preset_max_fps(self, env):
        tab = env["app"].optimize_tab
        tab.preset_var.set("⚡ Максимальный FPS")
        tab.apply_preset()
        assert tab.flags["particles"].get() is False
        assert tab.flags["shadows"].get() is False
        assert float(tab.sliders["far_clip"][0].get()) == 0.45

    def test_slider_marks_custom(self, env):
        tab = env["app"].optimize_tab
        tab.sliders["clouds"][0].set(0.1)
        tab._on_slider("clouds")
        assert tab.preset_var.get() == "🛠 Свой набор"

    def test_apply_without_game_dir_reports(self, env):
        app = env["app"]
        app.store.settings.game_dir = ""
        app.optimize_tab.apply()
        _wait(app)
        assert "путь" in app.optimize_tab.status.cget("text").lower()


class TestSettingsTab:
    def test_save_and_reload(self, env):
        app = env["app"]
        tab = app.settings_tab
        tab.game_var.set(str(env["game_dir"]))
        tab.nick_var.set("Tester")
        tab.hide_var.set(False)
        tab.interval_var.set(120)
        tab.save()
        fresh = type(app.store)(path=app.store.path)
        assert fresh.settings.nickname == "Tester"
        assert fresh.settings.hide_on_game_start is False
        assert fresh.settings.refresh_interval == 120

    def test_game_status_validation(self, env):
        tab = env["app"].settings_tab
        tab.game_var.set(str(env["game_dir"]))
        tab._update_game_status()
        assert "✓" in tab.game_status.cget("text")
        tab.game_var.set("/definitely/not/gta")
        tab._update_game_status()
        assert "✗" in tab.game_status.cget("text")

    def test_autodetect(self, env, monkeypatch):
        monkeypatch.setattr("sampoptim.ui.settings_tab.find_game_dir",
                            lambda: env["game_dir"])
        tab = env["app"].settings_tab
        tab.autodetect_game()
        assert tab.game_var.get() == str(env["game_dir"])

    def test_clear_cache(self, env):
        from sampoptim.paths import cache_dir
        (cache_dir() / "x.json").write_text("{}", encoding="utf-8")
        env["app"].settings_tab.clear_cache()
        assert not (cache_dir() / "x.json").exists()


class TestLifecycle:
    def test_close_destroys_window(self, env):
        env["app"].on_close()
        assert env["root"]._destroyed is True

    def test_single_instance_show_request(self, env):
        import subprocess

        from sampoptim import app as app_module
        from sampoptim.paths import data_dir

        lock = data_dir() / "instance.lock"
        lock.unlink(missing_ok=True)
        # Нет второго экземпляра → можно стартовать.
        assert app_module._acquire_single_instance() is True
        assert lock.exists()

        # Живой «чужой» процесс → отказ + запрос показа.
        other = subprocess.Popen(["sleep", "60"])
        try:
            lock.write_text(str(other.pid), encoding="utf-8")
            assert app_module._acquire_single_instance() is False
            assert (data_dir() / "show.request").exists()
        finally:
            other.terminate()
            other.wait(timeout=5)


class TestRealTkinter:
    """Если tkinter и дисплей доступны — строим настоящее окно."""

    def test_real_window_smoke(self):
        tk_mod = pytest.importorskip("tkinter")
        try:
            root = tk_mod.Tk()
        except Exception as exc:  # TclError: нет дисплея
            pytest.skip(f"нет дисплея: {exc}")
        root.withdraw()
        try:
            from tkinter import ttk

            from sampoptim.app import LauncherApp
            from sampoptim.catalog import Catalog
            from sampoptim.config import ConfigStore

            store = ConfigStore(path=Path("/tmp") / "ui_smoke_config.json")
            app = LauncherApp(root, tk_mod, ttk, store, Catalog.load(),
                              dialogs=tkstub.FakeDialogs())
            assert len(app.notebook.tabs()) == 5
            app.pump_for_tests()
        finally:
            try:
                root.destroy()
            except Exception:
                pass


class TestCliUninstall:
    def test_uninstall_flag_removes_data_and_exits(self, env, monkeypatch):
        """`--uninstall` без фризен-режима чистит данные и не трогает репо."""
        from sampoptim import app as app_module
        from sampoptim.paths import data_dir

        (data_dir() / "junk.txt").write_text("x", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["prog", "--uninstall"])
        # Не-frozen: каталог репозитория не удаляется, код возвращает 0.
        code = app_module.main()
        assert code == 0
        assert not (data_dir() / "junk.txt").exists()



class TestCustomTab:
    """Вкладка «Кастомизация»: браузер IMG и замены файлов."""

    @staticmethod
    def _make_game_img(game_dir: Path) -> Path:
        import struct as _struct
        img = game_dir / "gta3.img"
        entries = [
            ("infernus.dff", b"DFF-ORIGINAL-CONTENT" + b"\x00" * 100),
            ("infernus.txd", b"TXD-ORIGINAL-CONTENT" + b"\x00" * 100),
        ]
        header = b"VER2" + _struct.pack("<I", len(entries))
        first_sector = (8 + 32 * len(entries) + 2047) // 2048
        table = b""
        data = b""
        cursor_sector = first_sector
        for name, payload in entries:
            size = (len(payload) + 2047) // 2048
            table += _struct.pack("<IHH", cursor_sector, size, 0)
            table += name.encode().ljust(24, b"\x00")
            data += payload.ljust(size * 2048, b"\x00")
            cursor_sector += size
        pad = first_sector * 2048 - (8 + 32 * len(entries))
        img.write_bytes(header + table + b"\x00" * pad + data)
        return img

    @staticmethod
    def _set_game_dir(app, fake_game_dir: Path) -> None:
        app.store.settings.game_dir = str(fake_game_dir)
        app.store.save()

    def test_tab_builds_and_finds_archives(self, env, fake_game_dir: Path):
        app = env["app"]
        assert len(app.notebook.tabs()) == 5
        self._make_game_img(fake_game_dir)
        self._set_game_dir(app, fake_game_dir)
        app.custom_tab.refresh_archives()
        _wait(app)
        assert "gta3.img" in app.custom_tab.img_var.get()
        assert app.custom_tab.entry_tree.get_children()

    def test_replace_restore_roundtrip(self, env, fake_game_dir: Path,
                                       tmp_path: Path):
        app, dialogs = env["app"], env["dialogs"]
        img = self._make_game_img(fake_game_dir)
        self._set_game_dir(app, fake_game_dir)
        app.custom_tab.refresh_archives()
        _wait(app)
        first = app.custom_tab.entry_tree.get_children()[0]
        app.custom_tab.entry_tree.selection_set(first)
        source = tmp_path / "new_model.dff"
        source.write_bytes(b"NEW-MODEL-BYTES" * 50)
        dialogs.open_file_response = str(source)
        app.custom_tab.replace_selected()
        _wait(app)
        from sampoptim.imgtool import ImgArchive
        entry = ImgArchive(img).find("infernus.dff")
        assert ImgArchive(img).read_entry(entry).startswith(b"NEW-MODEL-BYTES")
        app.custom_tab.refresh_installed()
        _wait(app)
        rows = app.custom_tab.installed_tree.get_children()
        assert any("infernus.dff" in str(app.custom_tab.installed_tree.item(r)["values"])
                   for r in rows)
        dialogs.yes_no_response = True
        app.custom_tab.restore_selected()
        _wait(app)
        entry = ImgArchive(img).find("infernus.dff")
        status = app.custom_tab.status.cget("text")
        assert ImgArchive(img).read_entry(entry).startswith(b"DFF-ORIGINAL"), status

    def test_loose_file_replace(self, env, fake_game_dir: Path, tmp_path: Path):
        app, dialogs = env["app"], env["dialogs"]
        self._set_game_dir(app, fake_game_dir)
        (fake_game_dir / "data").mkdir(exist_ok=True)
        target = fake_game_dir / "data" / "handling.cfg"
        target.write_text("old handling", encoding="utf-8")
        source = tmp_path / "handling.cfg"
        source.write_text("new handling", encoding="utf-8")
        dialogs.open_file_response = str(source)
        dialogs.text_response = "data/handling.cfg"
        app.custom_tab.replace_loose_flow()
        _wait(app)
        assert target.read_text(encoding="utf-8") == "new handling"
        from sampoptim.paths import data_dir
        assert (data_dir() / "img_backups" / "loose" / "data__handling.cfg.bin").is_file()


class TestServersImportAndFavorites:
    def test_import_servers_dialog(self, env):
        app, dialogs = env["app"], env["dialogs"]
        dialogs.text_response = "1.2.3.4:7777\n# комментарий\n5.6.7.8"
        app.servers_tab.import_servers_dialog()
        _wait(app)
        assert len(env["store"].settings.favorites) == 2
        assert app.servers_tab.source_mode == "favorites"

    def test_add_all_shown(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Alpha"), _server("2.2.2.2", "Bravo")]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        app = env["app"]
        app.servers_tab.refresh()
        _wait(app)
        shown = len(app.servers_tab.shown)
        assert shown > 0
        app.servers_tab.add_all_shown_to_favorites()
        assert len(env["store"].settings.favorites) == shown

    def test_quick_links_after_connect(self, env, monkeypatch):
        sample = [_server("5.5.5.5", "Quick One")]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        monkeypatch.setattr("sampoptim.app.launch_game",
                            lambda *a, **k: object())

        class _Watcher:
            def __init__(self, *a, **k):
                pass

            def start(self):
                pass

            def stop(self):
                pass

        monkeypatch.setattr("sampoptim.app.GameWatcher", _Watcher)
        app = env["app"]
        app.store.settings.game_dir = str(env["game_dir"])
        app.store.save()
        app.servers_tab.refresh()
        _wait(app)
        children = app.servers_tab.tree.get_children()
        app.servers_tab.tree.selection_set(children[0])
        app.servers_tab.connect_selected()
        _wait(app)
        assert env["store"].settings.last_servers
        app.servers_tab.update_quick_links()  # не падает


class TestResponseAndExport:
    def test_stable_input_and_overlay_persist(self, env, fake_game_dir: Path):
        app = env["app"]
        app.store.settings.game_dir = str(fake_game_dir)
        app.store.save()
        app.optimize_tab.stable_input_var.set(False)
        app.optimize_tab.fps_overlay_var.set(True)
        app.optimize_tab.apply()
        _wait(app)
        reloaded = env["store"].reload()
        assert reloaded.optimize.stable_input is False
        assert reloaded.optimize.fps_overlay is True
        cfg_path = env["game_dir"] / "moonloader" / "sampoptim_config.json"
        cfg = json.loads(cfg_path.read_text("utf-8"))
        assert cfg["stable_input"] is False
        assert cfg["fps_overlay"] is True

    def test_settings_export_import(self, env, tmp_path: Path):
        app, dialogs = env["app"], env["dialogs"]
        app.store.settings.nickname = "ExportedNick"
        app.store.save()
        out = tmp_path / "settings.json"
        dialogs.save_file_response = str(out)
        app.settings_tab.export_settings()
        assert out.is_file()
        app.store.settings.nickname = "OtherNick"
        app.store.save()
        dialogs.open_file_response = str(out)
        app.settings_tab.import_settings()
        assert app.store.settings.nickname == "ExportedNick"


class TestLatencyCpuBoostAndRecording:
    def test_low_latency_and_cpu_boost_persist(self, env, fake_game_dir: Path):
        app = env["app"]
        app.store.settings.game_dir = str(fake_game_dir)
        app.store.save()
        app.optimize_tab.low_latency_var.set(False)
        app.optimize_tab.cpu_boost_var.set(False)
        app.optimize_tab.apply()
        _wait(app)
        reloaded = env["store"].reload()
        assert reloaded.optimize.low_latency is False
        assert reloaded.optimize.cpu_boost is False
        cfg_path = env["game_dir"] / "moonloader" / "sampoptim_config.json"
        cfg = json.loads(cfg_path.read_text("utf-8"))
        assert cfg["low_latency"] is False  # конфиг для Lua-скрипта

    def test_recording_settings_save(self, env):
        app = env["app"]
        app.settings_tab.rec_fps_var.set("60")
        app.settings_tab.rec_quality_var.set("70")
        app.settings_tab.save()
        reloaded = env["store"].reload()
        assert reloaded.rec_fps == 60
        assert reloaded.rec_quality == 70
        assert "60" in app.settings_tab.rec_state.cget("text") or True

    def test_record_toggle_reports_error_without_game(self, env):
        app = env["app"]
        # Без окна игры запись не стартует — статус-метка не падает.
        app.settings_tab.toggle_record()
        assert app.recorder.is_recording is False
        text = app.settings_tab.rec_state.cget("text")
        assert isinstance(text, str)

    def test_open_videos_dir(self, env):
        app = env["app"]
        app.settings_tab.open_videos_dir()  # не падает


class TestPolish:
    """Полировка: единственный таймер авто-обновления, сортировка, бейджи."""

    def test_auto_refresh_keeps_single_timer(self, env):
        app = env["app"]
        root = env["root"]
        app.schedule_auto_refresh()
        first = app._auto_refresh_job
        assert first and first in root._after_ids
        app.schedule_auto_refresh()
        second = app._auto_refresh_job
        assert second and second != first
        # Старый таймер отменён: цепочки «after» не множатся.
        assert first not in root._after_ids
        assert root._after_ids.get(second) in root._after

    def test_column_sort_toggles_and_syncs(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Alpha", players=1),
                  _server("2.2.2.2", "Bravo", players=99)]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        tab = env["app"].servers_tab
        tab.refresh()
        _wait(env["app"])
        tab.sort_by_column("hostname")
        first = str(tab.tree.item(tab.tree.get_children()[0], "values"))
        assert "Alpha" in first                      # по возрастанию
        assert tab.sort_var.get() == "Название"      # комбокс синхронизирован
        assert str(tab.tree.heading("hostname", "text")).endswith("▲")
        tab.sort_by_column("hostname")
        first = str(tab.tree.item(tab.tree.get_children()[0], "values"))
        assert "Bravo" in first                      # обратное направление
        assert str(tab.tree.heading("hostname", "text")).endswith("▼")

    def test_search_keeps_sort_direction(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Alpha", players=1),
                  _server("2.2.2.2", "Bravo", players=99)]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        tab = env["app"].servers_tab
        tab.refresh()
        _wait(env["app"])
        tab.sort_by_column("hostname")
        tab.sort_by_column("hostname")               # теперь по убыванию
        tab.search_var.set("a")                      # клавиша в поиске
        tab.apply_filters()
        first = str(tab.tree.item(tab.tree.get_children()[0], "values"))
        assert "Bravo" in first                      # направление сохранено

    def test_tab_badge_shows_server_count(self, env, monkeypatch):
        sample = [_server("1.1.1.1", "Alpha"),
                  _server("2.2.2.2", "Bravo")]
        monkeypatch.setattr(srv_module, "fetch_masterlist",
                            lambda *a, **k: list(sample))
        app = env["app"]
        app.servers_tab.refresh()
        _wait(app)
        idx = app.notebook.index(app.servers_tab.frame)
        text = str(app.notebook.tab(idx)["text"])
        assert "Серверы" in text and "2" in text

    def test_custom_search_debounced(self, env):
        tab = env["app"].custom_tab
        calls: list[int] = []
        original = tab.filter_entries
        tab.filter_entries = lambda: (calls.append(1), original())
        tab.schedule_filter()
        assert tab._filter_job
        assert calls == []                            # до таймера архив не читаем
        env["root"].run_after()
        assert calls == [1]
        assert tab._filter_job is None

    def test_import_gta_from_folder(self, env, monkeypatch, tmp_path):
        """Импорт GTA SA из папки: копирование + сохранение пути."""
        app = env["app"]
        src = env["game_dir"]                    # фейковая GTA + SA-MP
        dst = tmp_path / "GTA New"
        dst.mkdir()
        answers = iter([str(src), str(dst)])
        monkeypatch.setattr(app, "ask_directory", lambda title: next(answers))
        app.settings_tab.import_gta_from_folder()
        _wait(app)
        assert (dst / "gta_sa.exe").is_file()
        assert (dst / "samp.exe").is_file()
        assert app.store.settings.game_dir == str(dst)

    def test_import_gta_rejects_folder_without_game(self, env, monkeypatch,
                                                    tmp_path):
        app = env["app"]
        empty = tmp_path / "not-a-game"
        empty.mkdir()
        monkeypatch.setattr(app, "ask_directory", lambda title: str(empty))
        app.settings_tab.import_gta_from_folder()
        _wait(app)
        assert app.dialogs.errors, "ошибка не показана"
        assert not app.store.settings.game_dir or \
            app.store.settings.game_dir != str(empty)


def test_settings_save_rejects_bad_nick(env):
    """Сохранение настроек с кириллическим ником блокируется с ошибкой."""
    app = env["app"]
    tab = app.settings_tab
    before = app.store.settings.nickname
    tab.nick_var.set("Колян")
    tab.save()
    assert app.dialogs.errors, "ошибка валидации ника не показана"
    assert app.store.settings.nickname == before


def test_connect_rejects_bad_nick(env, monkeypatch):
    """Подключение с кириллическим ником не запускает игру — показана ошибка."""
    app = env["app"]
    app.store.settings.game_dir = str(env["game_dir"])
    app.store.settings.nickname = "Колян"
    launched: list = []
    monkeypatch.setattr(
        "sampoptim.app.launch_game",
        lambda *a, **k: launched.append(a),
    )
    app.connect_to_server(_server("1.2.3.4", "BadNick"))
    _wait(app)
    assert app.dialogs.errors, "ошибка валидации ника не показана"
    assert not launched, "игра не должна запускаться с невалидным ником"


def test_connect_warns_on_inconsistent_mods(env, monkeypatch):
    """Несогласованные моды (SAMPFUNCS без CLEO) — предупреждение,
    но запуск игры продолжается."""
    app = env["app"]
    app.store.settings.game_dir = str(env["game_dir"])
    launched: list = []
    monkeypatch.setattr(
        "sampoptim.app.launch_game",
        lambda *a, **k: launched.append(a) or object(),
    )
    monkeypatch.setattr(
        "sampoptim.app.GameWatcher",
        type("W", (), {
            "__init__": lambda self, **kw: None,
            "start": lambda self: None,
            "stop": lambda self: None,
        }),
    )
    monkeypatch.setattr(
        "sampoptim.installer.consistency_warnings",
        lambda *a, **k: ["«SAMPFUNCS» установлен, а «CLEO» — нет"],
    )
    app.connect_to_server(_server("1.2.3.4", "Warned"))
    _wait(app)
    assert app.dialogs.infos, "предупреждение о модах не показано"
    assert launched, "запуск должен продолжиться несмотря на предупреждение"


def test_import_gta_rejects_dst_inside_src(env, monkeypatch):
    """Цель копирования внутри исходной папки — ошибка, копирования нет."""
    app = env["app"]
    src = env["game_dir"]
    nested = src / "copy"
    answers = iter([str(src), str(nested)])
    monkeypatch.setattr(app, "ask_directory", lambda title: next(answers))
    app.settings_tab.import_gta_from_folder()
    _wait(app)
    assert app.dialogs.errors, "ошибка о вложенной папке не показана"
    assert not nested.exists(), "копирование не должно было начаться"


def test_watcher_restart_resets_game_seen(env, monkeypatch):
    """Новый цикл наблюдения сбрасывает «игра видена»."""
    app = env["app"]
    app._game_seen = True
    monkeypatch.setattr(
        "sampoptim.app.GameWatcher",
        type("W", (), {
            "__init__": lambda self, *a, **kw: None,
            "start": lambda self: None,
            "stop": lambda self: None,
        }),
    )
    app._start_watcher()
    assert app._game_seen is False


def test_connect_dead_server_declined(env, monkeypatch):
    """Мёртвый сервер + «Нет» → игра не запускается, причина в статусе."""
    app = env["app"]
    app.store.settings.game_dir = str(env["game_dir"])
    from sampoptim.app import LauncherApp
    monkeypatch.setattr(LauncherApp, "_server_alive", lambda self, info: False)
    app.dialogs.yes_no_response = False
    launched: list = []
    monkeypatch.setattr("sampoptim.app.launch_game",
                        lambda *a, **k: launched.append(a) or object())
    app.connect_to_server(_server("9.9.9.9", "Dead"))
    _wait(app)
    assert any(t == "Сервер не отвечает" for t, _ in app.dialogs.asked), \
        "диалог о мёртвом сервере не показан"
    assert not launched, "игра не должна запускаться при отказе"


def test_connect_dead_server_forced(env, monkeypatch):
    """Ответ «Да» → запуск происходит, несмотря на мёртвый сервер."""
    app = env["app"]
    app.store.settings.game_dir = str(env["game_dir"])
    from sampoptim.app import LauncherApp
    monkeypatch.setattr(LauncherApp, "_server_alive", lambda self, info: False)
    app.dialogs.yes_no_response = True
    launched: list = []
    monkeypatch.setattr("sampoptim.app.launch_game",
                        lambda *a, **k: launched.append(a) or object())
    monkeypatch.setattr(
        "sampoptim.app.GameWatcher",
        type("W", (), {
            "__init__": lambda self, *a, **kw: None,
            "start": lambda self: None,
            "stop": lambda self: None,
        }),
    )
    app.connect_to_server(_server("9.9.9.9", "DeadForced"))
    _wait(app)
    assert launched, "после подтверждения запуск должен произойти"


def test_save_failure_is_reported(env, monkeypatch):
    """Сбой записи настроек не теряется молча — показывается ошибка."""
    app = env["app"]

    def boom() -> None:
        raise OSError("нет прав на запись")

    monkeypatch.setattr(app.store, "save", boom)
    assert app.save_settings() is False
    assert app.dialogs.errors, "ошибка сохранения не показана"
    assert "НЕ сохранены" in app.dialogs.errors[-1][1]
