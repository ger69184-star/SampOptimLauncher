"""Реализация UDP-протокола опроса SA-MP / open.mp серверов.

Спецификация: https://open.mp/docs/tutorials/QueryMechanism

Пакет:  "SAMP" + IP(4) + порт(2, LE) + opcode(1) [+ payload].
Ответ содержит тот же 11-байтовый заголовок, затем данные opcode-а:

  'i' — пароль(1) + игроки(2) + макс. игроков(2) + длина hostname(4) + hostname
        + длина gamemode(4) + gamemode + длина language(4) + language
  'r' — количество правил(2), затем пары: длина ключа(1)+ключ+длина значения(1)+значение
  'p' — 4 эхо-байта (для измерения пинга)
"""

from __future__ import annotations

import socket
import struct
import time
from collections.abc import Iterable
from dataclasses import dataclass, field

HEADER_LEN = 11


class QueryError(Exception):
    """Базовая ошибка опроса."""


class QueryTimeout(QueryError):
    """Сервер не ответил за отведённое время."""


@dataclass
class ServerInfo:
    """Информация о сервере (независимо от источника данных)."""

    ip: str
    port: int = 7777
    hostname: str = ""
    gamemode: str = ""
    language: str = ""
    players: int = 0
    max_players: int = 0
    password: bool = False
    ping: int = -1
    version: str = ""
    mapname: str = ""
    website: str = ""
    online: bool = False
    source: str = ""          # masterlist | query | favorite | manual
    raw: dict = field(default_factory=dict)

    @property
    def address(self) -> str:
        return f"{self.ip}:{self.port}"

    @property
    def key(self) -> str:
        """Уникальный ключ сервера (ip:port)."""
        return self.address.lower()

    @property
    def players_str(self) -> str:
        return f"{self.players}/{self.max_players}"

    def to_dict(self) -> dict:
        return {
            "ip": self.ip,
            "port": self.port,
            "hostname": self.hostname,
            "gamemode": self.gamemode,
            "language": self.language,
            "players": self.players,
            "max_players": self.max_players,
            "password": self.password,
            "ping": self.ping,
            "version": self.version,
            "mapname": self.mapname,
            "website": self.website,
            "online": self.online,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ServerInfo:
        known = {f: data.get(f) for f in (
            "ip", "port", "hostname", "gamemode", "language", "players",
            "max_players", "password", "ping", "version", "mapname",
            "website", "online", "source",
        ) if f in data}
        obj = cls(**known)  # type: ignore[arg-type]
        if not isinstance(obj.port, int):
            try:
                obj.port = int(obj.port)
            except (TypeError, ValueError):
                obj.port = 7777
        for name in ("players", "max_players", "ping"):
            value = getattr(obj, name)
            if not isinstance(value, int):
                try:
                    setattr(obj, name, int(value))
                except (TypeError, ValueError):
                    setattr(obj, name, -1 if name == "ping" else 0)
        obj.password = bool(obj.password)
        obj.online = bool(obj.online)
        return obj


# ---------------------------------------------------------------------------
# Формирование пакетов
# ---------------------------------------------------------------------------

def parse_address(address: str, default_port: int = 7777) -> tuple[str, int]:
    """Разбирает 'ip', 'ip:port', '[ipv6]:port'. IPv4 обязателен для SA-MP."""
    address = (address or "").strip()
    if not address:
        raise QueryError("Пустой адрес сервера")
    ip, port = address, default_port
    if address.startswith("["):  # [::1]:7777
        try:
            host, rest = address[1:].split("]", 1)
            ip = host
            if rest.startswith(":"):
                port = int(rest[1:])
        except ValueError as exc:
            raise QueryError(f"Некорректный адрес: {address}") from exc
    elif address.count(":") == 1:
        host, maybe_port = address.split(":")
        ip = host
        try:
            port = int(maybe_port)
        except ValueError as exc:
            raise QueryError(f"Некорректный порт в адресе: {address}") from exc
    if not (0 < port < 65536):
        raise QueryError(f"Порт вне диапазона: {port}")
    return ip, port


def _ipv4_bytes(ip: str) -> bytes:
    try:
        return socket.inet_aton(ip)
    except OSError as exc:
        raise QueryError(f"Некорректный IPv4-адрес: {ip}") from exc


def build_packet(ip: str, port: int, opcode: bytes | str, payload: bytes = b"") -> bytes:
    if isinstance(opcode, str):
        opcode = opcode.encode("ascii")
    if len(opcode) != 1:
        raise QueryError("Opcode должен быть одним байтом")
    return b"SAMP" + _ipv4_bytes(ip) + struct.pack("<H", port) + opcode + payload


def build_ping_packet(ip: str, port: int, nonce: bytes | None = None) -> bytes:
    nonce = nonce or b"\x01\x02\x03\x04"
    if len(nonce) != 4:
        raise QueryError("Nonce для ping должен быть 4 байта")
    return build_packet(ip, port, b"p", nonce)


# ---------------------------------------------------------------------------
# Разбор ответов
# ---------------------------------------------------------------------------

def _expect_header(data: bytes, ip: str, port: int, opcode: bytes) -> None:
    if len(data) < HEADER_LEN:
        raise QueryError("Слишком короткий ответ")
    if data[:4] != b"SAMP":
        raise QueryError("Ответ не начинается с SAMP")
    if data[4:8] != _ipv4_bytes(ip) or data[8:10] != struct.pack("<H", port):
        raise QueryError("Заголовок ответа не совпадает с запросом")
    if data[10:11] != opcode:
        raise QueryError("Неожиданный opcode в ответе")


def _read_string(data: bytes, offset: int, length_size: int) -> tuple[str, int]:
    if offset + length_size > len(data):
        raise QueryError("Обрезанная длина строки")
    if length_size == 4:
        (length,) = struct.unpack_from("<I", data, offset)
    elif length_size == 2:
        (length,) = struct.unpack_from("<H", data, offset)
    else:
        length = data[offset]
    offset += length_size
    if length > 4096:
        raise QueryError("Подозрительно длинная строка в ответе")
    if offset + length > len(data):
        raise QueryError("Обрезанная строка в ответе")
    raw = data[offset:offset + length]
    return _decode_text(raw), offset + length


def _decode_text(raw: bytes) -> str:
    """SA-MP отдаёт hostname в кодировке сервера; пробуем cp1251/utf-8."""
    for enc in ("utf-8", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def parse_info_response(data: bytes, ip: str, port: int) -> dict:
    """Разбирает ответ на opcode 'i'."""
    _expect_header(data, ip, port, b"i")
    offset = HEADER_LEN
    if offset + 1 + 2 + 2 > len(data):
        raise QueryError("Обрезанный ответ 'i'")
    password = data[offset] == 1
    offset += 1
    players, max_players = struct.unpack_from("<HH", data, offset)
    offset += 4
    hostname, offset = _read_string(data, offset, 4)
    gamemode, offset = _read_string(data, offset, 4)
    language, offset = _read_string(data, offset, 4)
    return {
        "password": password,
        "players": players,
        "max_players": max_players,
        "hostname": hostname,
        "gamemode": gamemode,
        "language": language,
    }


def parse_rules_response(data: bytes, ip: str, port: int) -> dict[str, str]:
    _expect_header(data, ip, port, b"r")
    offset = HEADER_LEN
    if offset + 2 > len(data):
        raise QueryError("Обрезанный ответ 'r'")
    (count,) = struct.unpack_from("<H", data, offset)
    offset += 2
    rules: dict[str, str] = {}
    for _ in range(min(count, 64)):
        key, offset = _read_string(data, offset, 1)
        value, offset = _read_string(data, offset, 1)
        rules[key] = value
    return rules


def parse_ping_response(data: bytes, ip: str, port: int, nonce: bytes = b"\x01\x02\x03\x04") -> None:
    _expect_header(data, ip, port, b"p")
    if data[HEADER_LEN:HEADER_LEN + 4] != nonce:
        raise QueryError("Nonce ping-ответа не совпадает")


def parse_players_response(data: bytes, ip: str, port: int) -> list[dict]:
    """Разбирает ответ на opcode 'c' (список игроков)."""
    _expect_header(data, ip, port, b"c")
    offset = HEADER_LEN
    if offset + 2 > len(data):
        raise QueryError("Обрезанный ответ 'c'")
    (count,) = struct.unpack_from("<H", data, offset)
    offset += 2
    players: list[dict] = []
    for _ in range(min(count, 1024)):
        name, offset = _read_string(data, offset, 1)
        if offset + 4 > len(data):
            break
        (score,) = struct.unpack_from("<i", data, offset)
        offset += 4
        players.append({"name": name, "score": score})
    return players


# ---------------------------------------------------------------------------
# Сетевой опрос
# ---------------------------------------------------------------------------

class SampQuerier:
    """Синхронный опрос одного сервера; пригоден для работы из потоков."""

    def __init__(self, timeout: float = 2.0) -> None:
        self.timeout = timeout

    def _exchange(self, ip: str, port: int, packet: bytes) -> bytes:
        try:
            addr = socket.gethostbyname(ip)
        except OSError as exc:
            raise QueryError(f"Не удалось разрешить имя {ip}") from exc
        family = socket.AF_INET
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.settimeout(self.timeout)
            try:
                sock.sendto(packet, (addr, port))
                data, _ = sock.recvfrom(4096)
            except TimeoutError as exc:
                raise QueryTimeout(f"{addr}:{port} не ответил") from exc
            except ConnectionResetError as exc:
                # Windows: ICMP «порт недоступен» приходит как сброс UDP
                # (WSAECONNRESET/10054) — трактуем как отсутствие ответа.
                raise QueryTimeout(f"{addr}:{port} не ответил") from exc
            except OSError as exc:
                raise QueryError(str(exc)) from exc
        return data

    def ping(self, ip: str, port: int = 7777) -> int:
        nonce = bytes((int(time.time() * 1000) & 0xFF,) * 4)
        packet = build_ping_packet(ip, port, nonce)
        started = time.perf_counter()
        data = self._exchange(ip, port, packet)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        parse_ping_response(data, ip, port, nonce)
        return max(1, int(round(elapsed_ms)))

    def info(self, ip: str, port: int = 7777) -> ServerInfo:
        data = self._exchange(ip, port, build_packet(ip, port, b"i"))
        parsed = parse_info_response(data, ip, port)
        return ServerInfo(
            ip=ip, port=port, online=True, source="query",
            password=parsed["password"], players=parsed["players"],
            max_players=parsed["max_players"], hostname=parsed["hostname"],
            gamemode=parsed["gamemode"], language=parsed["language"],
        )

    def rules(self, ip: str, port: int = 7777) -> dict[str, str]:
        data = self._exchange(ip, port, build_packet(ip, port, b"r"))
        return parse_rules_response(data, ip, port)

    def full_query(self, ip: str, port: int = 7777) -> ServerInfo:
        """Опрос 'i' + 'r' + ping; объединяет результат в один ServerInfo.

        Три раунда идут параллельно: при последовательном опросе
        добавление офлайн-сервера занимало до трёх таймаутов подряд.
        """
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=3,
                                thread_name_prefix="samp-full") as pool:
            fut_info = pool.submit(self.info, ip, port)
            fut_ping = pool.submit(self.ping, ip, port)
            fut_rules = pool.submit(self.rules, ip, port)
            info = fut_info.result()   # сервер недоступен — здесь и всплывёт
            try:
                info.ping = fut_ping.result()
            except QueryError:
                info.ping = -1
            try:
                rules = fut_rules.result()
            except QueryError:
                rules = {}
        info.version = rules.get("version", "")
        info.mapname = rules.get("mapname", "")
        info.website = rules.get("weburl", "")
        info.raw["rules"] = rules
        return info


def query_many(addresses: Iterable[tuple[str, int]], timeout: float = 2.0,
               limit: int = 32) -> list[ServerInfo | None]:
    """Опрашивает список адресов пулом потоков; None = нет ответа."""
    from concurrent.futures import ThreadPoolExecutor

    addresses = list(addresses)
    querier = SampQuerier(timeout=timeout)

    def _one(addr: tuple[str, int]) -> ServerInfo | None:
        try:
            return querier.full_query(addr[0], addr[1])
        except QueryError:
            return None

    if not addresses:
        return []
    workers = max(1, min(limit, len(addresses)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="samp-query") as pool:
        return list(pool.map(_one, addresses))
