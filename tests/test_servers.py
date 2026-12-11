"""Тесты списка серверов: парсинг мастер-листов, фильтры, избранное."""

from __future__ import annotations

import pytest

from sampoptim import servers as srv
from sampoptim.query import ServerInfo

OPENMP_SAMPLE = [
    {
        "ip": "5.101.0.10:7777",
        "hn": "ROLEPLAY SERVER [RUS]",
        "gm": "Grand Larceny",
        "la": "Russian",
        "pc": 120,
        "pm": 200,
        "pa": False,
        "vn": "0.3.7-R2",
    },
    {
        # Вложенный вид core (так API отдаёт иногда)
        "ip": "1.2.3.4:7777",
        "core": {
            "ip": "1.2.3.4:7777",
            "hn": "DM Arena",
            "gm": "DM",
            "la": "English",
            "pc": 10,
            "pm": 32,
            "pa": True,
            "vn": "0.3.7-R2",
        },
    },
    {"ip": ""},          # мусор — пропускается
    "not-a-dict",        # мусор — пропускается
    {
        "ip": "5.101.0.10:7777",   # дубликат
        "hn": "DUPLICATE",
        "gm": "x", "la": "x", "pc": 1, "pm": 1, "pa": False,
    },
]

MARKSKI_SAMPLE = [
    {
        "success": True,
        "ipAddr": "9.9.9.9:7777",
        "hostname": "Markski Server",
        "gameMode": "RP",
        "language": "Russian",
        "playersOnline": 55,
        "maxPlayers": 100,
        "password": False,
        "version": "0.3.7-R2",
        "mapName": "San Andreas",
        "website": "example.com",
    },
    {"success": False, "ipAddr": ""},
]


class TestMasterlistParsing:
    def test_openmp_short_keys(self):
        servers = srv.parse_masterlist(OPENMP_SAMPLE, source="openmp")
        # дубликат отброшен, пустой ip отброшен
        assert len(servers) == 2
        first = next(s for s in servers if s.ip == "5.101.0.10")
        assert first.hostname == "ROLEPLAY SERVER [RUS]"
        assert first.players == 120
        assert first.max_players == 200
        assert first.password is False
        assert first.version == "0.3.7-R2"
        assert first.source == "masterlist"

    def test_openmp_nested_core(self):
        servers = srv.parse_masterlist(OPENMP_SAMPLE, source="openmp")
        nested = next(s for s in servers if s.ip == "1.2.3.4")
        assert nested.hostname == "DM Arena"
        assert nested.password is True
        assert nested.port == 7777

    def test_openmp_long_keys(self):
        payload = [{
            "ip": "7.7.7.7:7778",
            "hostname": "Long Name",
            "gamemode": "Race",
            "language": "English",
            "players": 3,
            "maxplayers": 16,
            "password": True,
        }]
        servers = srv.parse_masterlist(payload, source="openmp")
        assert servers[0].hostname == "Long Name"
        assert servers[0].port == 7778
        assert servers[0].password is True

    def test_markski_schema(self):
        servers = srv.parse_masterlist(MARKSKI_SAMPLE, source="markski")
        assert len(servers) == 1
        s = servers[0]
        assert s.ip == "9.9.9.9"
        assert s.hostname == "Markski Server"
        assert s.players == 55
        assert s.mapname == "San Andreas"

    def test_rejects_non_list(self):
        with pytest.raises(srv.MasterlistError):
            srv.parse_masterlist({"servers": []})

    def test_fetch_masterlist_uses_fallback(self, monkeypatch):
        calls: list[str] = []

        def fake_get(url: str, timeout: float = 20.0):
            calls.append(url)
            if "open.mp" in url:
                raise srv.MasterlistError("нет сети")
            return MARKSKI_SAMPLE

        monkeypatch.setattr(srv, "_http_get_json", fake_get)
        result = srv.fetch_masterlist()
        assert len(result) == 1
        assert len(calls) == 2

    def test_fetch_masterlist_all_fail(self, monkeypatch):
        def fake_get(url: str, timeout: float = 20.0):
            raise srv.MasterlistError("boom")

        monkeypatch.setattr(srv, "_http_get_json", fake_get)
        with pytest.raises(srv.MasterlistError):
            srv.fetch_masterlist()


def _srv(hostname: str, players: int = 0, max_players: int = 100,
         password: bool = False, language: str = "Russian",
         gamemode: str = "RP", ip: str = "1.1.1.1", port: int = 7777,
         ping: int = -1) -> ServerInfo:
    return ServerInfo(ip=ip, port=port, hostname=hostname, players=players,
                      max_players=max_players, password=password,
                      language=language, gamemode=gamemode, ping=ping)


class TestFilters:
    def setUp(self):
        self.data = [
            _srv("Alpha", players=10),
            _srv("Beta", players=0),
            _srv("Gamma", players=100, max_players=100),
            _srv("Delta", players=5, password=True, language="English",
                 gamemode="DM", ip="2.2.2.2"),
        ]

    def test_search_by_name(self):
        self.setUp()
        result = srv.filter_servers(self.data, search="alph")
        assert [s.hostname for s in result] == ["Alpha"]

    def test_search_by_ip(self):
        self.setUp()
        result = srv.filter_servers(self.data, search="2.2.2.2")
        assert [s.hostname for s in result] == ["Delta"]

    def test_hide_password(self):
        self.setUp()
        result = srv.filter_servers(self.data, hide_password=True)
        assert "Delta" not in [s.hostname for s in result]

    def test_hide_full_and_empty(self):
        self.setUp()
        result = srv.filter_servers(self.data, hide_full=True, hide_empty=True)
        names = [s.hostname for s in result]
        # Gamma полный, Beta пустой — скрыты; Alpha и Delta остаются.
        assert names == ["Alpha", "Delta"]

    def test_language_filter(self):
        self.setUp()
        result = srv.filter_servers(self.data, language="english")
        assert [s.hostname for s in result] == ["Delta"]

    def test_combined(self):
        self.setUp()
        result = srv.filter_servers(self.data, search="a", hide_password=True,
                                    hide_empty=True)
        names = {s.hostname for s in result}
        assert names == {"Alpha", "Gamma"}


class TestSort:
    def test_sort_players_desc(self):
        data = [_srv("a", players=1), _srv("b", players=5), _srv("c", players=3)]
        result = srv.sort_servers(data, key="players", reverse=True)
        assert [s.hostname for s in result] == ["b", "c", "a"]

    def test_sort_ping_unknown_last(self):
        data = [_srv("a", ping=100), _srv("b", ping=-1), _srv("c", ping=30)]
        result = srv.sort_servers(data, key="ping", reverse=False)
        assert [s.hostname for s in result] == ["c", "a", "b"]

    def test_sort_ping_default_reverse_best_first(self):
        # Регресс: с reverse=True (по умолчанию из UI) «-1» и худший ping
        # оказывались первыми. Теперь всегда: лучший первый, без данных — в конец.
        data = [_srv("a", ping=100), _srv("b", ping=-1),
                _srv("c", ping=30), _srv("d", ping=5)]
        result = srv.sort_servers(data, key="ping")
        assert [s.hostname for s in result] == ["d", "c", "a", "b"]

    def test_sort_name(self):
        data = [_srv("beta"), _srv("Alpha"), _srv("charlie")]
        result = srv.sort_servers(data, key="name")
        assert [s.hostname for s in result] == ["Alpha", "beta", "charlie"]


class TestFavoritesHistory:
    def test_add_remove(self):
        info = _srv("Fav", ip="5.5.5.5")
        favs = srv.add_favorite([], info)
        assert srv.is_favorite(favs, "5.5.5.5:7777")
        favs2 = srv.add_favorite(favs, info)   # без дубликата
        assert len(favs2) == 1
        favs3 = srv.remove_favorite(favs2, "5.5.5.5:7777")
        assert favs3 == []

    def test_history_dedup_and_limit(self):
        history: list[dict] = []
        for i in range(60):
            history = srv.add_history(history, _srv(f"s{i}", ip=f"10.0.0.{i % 250}"))
        assert len(history) <= 50
        # Повторный вход того же сервера поднимает его наверх.
        target = ServerInfo.from_dict(history[10])
        history = srv.add_history(history, target)
        assert history[0]["ip"] == target.ip

    def test_cache_roundtrip(self):
        data = [_srv("A", ip="1.1.1.1", ping=42), _srv("B", ip="2.2.2.2")]
        payload = srv.servers_to_cache(data)
        back = srv.servers_from_cache(payload)
        assert [s.key for s in back] == ["1.1.1.1:7777", "2.2.2.2:7777"]
        assert back[0].ping == 42

    def test_cache_bad_payload(self):
        assert srv.servers_from_cache("не json") == []
        assert srv.servers_from_cache('{"a":1}') == []

    def test_make_manual_server(self):
        info = srv.make_manual_server("8.8.8.8:7779")
        assert info.ip == "8.8.8.8"
        assert info.port == 7779
        assert info.source == "manual"


class TestMerge:
    def test_merge_query_results(self):
        master = [
            _srv("Alive", ip="1.1.1.1"),
            _srv("Dead", ip="2.2.2.2"),
            _srv("NewFromQuery", ip="3.3.3.3"),
        ]
        queried = [
            ServerInfo(ip="1.1.1.1", hostname="Alive", players=9, online=True,
                      ping=12, source="query"),
            None,
            ServerInfo(ip="3.3.3.3", hostname="NewFromQuery", players=4,
                      online=True, ping=50, source="query"),
        ]
        merged = srv.merge_query_results(master, queried)
        by_ip = {s.ip: s for s in merged}
        assert by_ip["1.1.1.1"].players == 9
        assert by_ip["2.2.2.2"].online is False
        assert by_ip["3.3.3.3"].players == 4
