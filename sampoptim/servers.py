"""Список серверов: мастер-листы, поиск, фильтры, избранное, история."""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from typing import Any

from . import __version__
from .query import ServerInfo, parse_address

# Основной мастер-лист (сообщество open.mp). Возвращает JSON-массив.
OPENMP_URL = "https://api.open.mp/servers"
# Запасной мастер-лист SAMonitor (тоже JSON-массив, другая схема).
MARKSKI_URL = "http://sam.markski.ar/api/GetAllServers"

USER_AGENT = f"SampOptimLauncher/{__version__}"


class MasterlistError(Exception):
    pass


def _http_get_json(url: str, timeout: float = 20.0) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except OSError as exc:
        raise MasterlistError(f"Не удалось получить список серверов: {exc}") from exc
    try:
        return json.loads(payload.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise MasterlistError("Мастер-лист вернул некорректный JSON") from exc


def _pick(obj: dict, *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in obj and obj[key] is not None:
            return obj[key]
    return default


def _split_address(value: str, default_port: int = 7777) -> tuple[str, int]:
    try:
        return parse_address(value, default_port)
    except Exception:
        return "", 0


def parse_openmp_entry(entry: Any) -> ServerInfo | None:
    """Разбор одной записи api.open.mp (поддерживает вложенный 'core')."""
    if not isinstance(entry, dict):
        return None
    obj = entry.get("core") if isinstance(entry.get("core"), dict) else entry
    ip = _pick(obj, "ip", "address", "ipAddr", default="")
    if not isinstance(ip, str) or not ip:
        ip = _pick(entry, "ip", "ipAddr", default="")
    if not isinstance(ip, str) or not ip:
        return None
    host, port = _split_address(ip)
    if not host:
        return None
    hostname = str(_pick(obj, "hn", "hostname", "name", default="") or "")
    return ServerInfo(
        ip=host,
        port=port,
        hostname=hostname,
        gamemode=str(_pick(obj, "gm", "gamemode", "gameMode", default="") or ""),
        language=str(_pick(obj, "la", "language", default="") or ""),
        players=int(_pick(obj, "pc", "players", "playersOnline", default=0) or 0),
        max_players=int(_pick(obj, "pm", "maxplayers", "maxPlayers", default=0) or 0),
        password=bool(_pick(obj, "pa", "password", default=False)),
        version=str(_pick(obj, "vn", "version", default="") or ""),
        mapname=str(_pick(obj, "mapname", "mapName", default="") or ""),
        website=str(_pick(obj, "weburl", "website", default="") or ""),
        online=True,
        source="masterlist",
        raw=obj if isinstance(obj, dict) else {},
    )


def parse_markski_entry(entry: Any) -> ServerInfo | None:
    """Разбор записи SAMonitor (GetAllServers)."""
    if not isinstance(entry, dict):
        return None
    ip = entry.get("ipAddr") or entry.get("ip") or ""
    if not isinstance(ip, str) or not ip:
        return None
    host, port = _split_address(ip)
    if not host:
        return None
    return ServerInfo(
        ip=host,
        port=port,
        hostname=str(entry.get("hostname") or entry.get("name") or ""),
        gamemode=str(entry.get("gameMode") or entry.get("gamemode") or ""),
        language=str(entry.get("language") or ""),
        players=int(entry.get("playersOnline") or entry.get("players") or 0),
        max_players=int(entry.get("maxPlayers") or entry.get("maxplayers") or 0),
        password=bool(entry.get("password") or entry.get("passworded") or False),
        version=str(entry.get("version") or ""),
        mapname=str(entry.get("mapName") or entry.get("mapname") or ""),
        website=str(entry.get("website") or entry.get("weburl") or ""),
        online=bool(entry.get("success", True)),
        source="masterlist",
        raw=entry,
    )


def parse_masterlist(payload: Any, source: str = "openmp") -> list[ServerInfo]:
    if not isinstance(payload, list):
        raise MasterlistError("Ожидался список серверов")
    parser = parse_openmp_entry if source == "openmp" else parse_markski_entry
    servers: list[ServerInfo] = []
    seen: set[str] = set()
    for entry in payload:
        info = parser(entry)
        if info is None or not info.ip:
            continue
        if info.key in seen:
            continue
        seen.add(info.key)
        servers.append(info)
    return servers


def fetch_masterlist(url: str | None = None, timeout: float = 20.0,
                     fallback: bool = True) -> list[ServerInfo]:
    """Загрузка списка серверов. Сначала open.mp, при сбое — запасной источник."""
    errors: list[str] = []
    sources: list[tuple[str, str]] = [(url or OPENMP_URL, "openmp")]
    if fallback and not url:
        sources.append((MARKSKI_URL, "markski"))
    for source_url, kind in sources:
        try:
            payload = _http_get_json(source_url, timeout=timeout)
            servers = parse_masterlist(payload, source=kind)
            if servers:
                return servers
            errors.append(f"{source_url}: пустой список")
        except MasterlistError as exc:
            errors.append(str(exc))
    raise MasterlistError("; ".join(errors) or "Список серверов недоступен")


# ---------------------------------------------------------------------------
# Поиск / фильтрация / сортировка
# ---------------------------------------------------------------------------

def filter_servers(
    servers: list[ServerInfo],
    search: str = "",
    hide_full: bool = False,
    hide_empty: bool = False,
    hide_password: bool = False,
    language: str = "",
    gamemode: str = "",
) -> list[ServerInfo]:
    """Текстовый поиск + простые фильтры (все — регистронезависимо)."""
    needle = (search or "").strip().lower()
    lang = (language or "").strip().lower()
    mode = (gamemode or "").strip().lower()
    result: list[ServerInfo] = []
    for srv in servers:
        if hide_full and srv.max_players and srv.players >= srv.max_players:
            continue
        if hide_empty and srv.players <= 0:
            continue
        if hide_password and srv.password:
            continue
        if lang and lang not in (srv.language or "").lower():
            continue
        if mode and mode not in (srv.gamemode or "").lower():
            continue
        if needle:
            haystack = " ".join((
                srv.hostname or "", srv.ip, str(srv.port),
                srv.gamemode or "", srv.language or "", srv.version or "",
            )).lower()
            if needle not in haystack:
                continue
        result.append(srv)
    return result


def sort_servers(servers: list[ServerInfo], key: str = "players",
                 reverse: bool = True) -> list[ServerInfo]:
    """Сортировка: players | ping | name | max | ip."""
    if key == "ping":
        # Лучший (минимальный) ping первым; -1 (нет данных) — всегда в конец.
        # Направление reverse здесь не применяется: иначе серверы без данных
        # и с худшим ping оказывались бы первыми.
        return sorted(servers, key=lambda s: (s.ping < 0, s.ping))
    if key == "name":
        return sorted(servers, key=lambda s: (s.hostname or "").lower(), reverse=False)
    if key == "max":
        return sorted(servers, key=lambda s: s.max_players, reverse=reverse)
    if key == "ip":
        return sorted(servers, key=lambda s: (s.ip, s.port), reverse=False)
    return sorted(servers, key=lambda s: s.players, reverse=reverse)


def merge_query_results(servers: list[ServerInfo],
                        queried: list[ServerInfo | None]) -> list[ServerInfo]:
    """Обновляет мастер-лист результатами прямого UDP-опроса."""
    by_key = {s.key: s for s in queried if s is not None}
    merged: list[ServerInfo] = []
    for srv in servers:
        fresh = by_key.get(srv.key)
        if fresh is not None:
            fresh.source = srv.source or "masterlist"
            fresh.raw = srv.raw or fresh.raw
            merged.append(fresh)
        else:
            srv.online = False
            merged.append(srv)
    # Серверы, которых не было в мастер-листе, но ответили на опрос.
    known = {s.key for s in servers}
    for key, fresh in by_key.items():
        if key not in known:
            merged.append(fresh)
    return merged


# ---------------------------------------------------------------------------
# Избранное / история
# ---------------------------------------------------------------------------

def add_favorite(favorites: list[dict], info: ServerInfo) -> list[dict]:
    result = [f for f in favorites if _fav_key(f) != info.key]
    data = info.to_dict()
    data["source"] = "favorite"
    result.insert(0, data)
    return result[:200]


def remove_favorite(favorites: list[dict], key: str) -> list[dict]:
    return [f for f in favorites if _fav_key(f) != key.lower()]


def is_favorite(favorites: list[dict], key: str) -> bool:
    return any(_fav_key(f) == key.lower() for f in favorites)


def _fav_key(entry: dict) -> str:
    ip = str(entry.get("ip", "")).lower()
    port = entry.get("port", 7777)
    try:
        port_i = int(port)
    except (TypeError, ValueError):
        port_i = 7777
    return f"{ip}:{port_i}"


def add_history(history: list[dict], info: ServerInfo, limit: int = 50) -> list[dict]:
    data = info.to_dict()
    data["source"] = "history"
    result = [h for h in history if _fav_key(h) != info.key]
    result.insert(0, data)
    return result[:limit]


def servers_to_cache(servers: list[ServerInfo]) -> str:
    return json.dumps([s.to_dict() for s in servers], ensure_ascii=False)


def servers_from_cache(payload: str) -> list[ServerInfo]:
    try:
        data = json.loads(payload)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    return [ServerInfo.from_dict(d) for d in data if isinstance(d, dict)]


def make_manual_server(address: str) -> ServerInfo:
    """Создаёт ServerInfo из введённого пользователем адреса."""
    ip, port = parse_address(address)
    return ServerInfo(ip=ip, port=port, source="manual", online=False)


def ping_sort_key(servers: list[ServerInfo]) -> Callable[[ServerInfo], tuple]:
    return lambda s: (s.ping < 0, s.ping)
