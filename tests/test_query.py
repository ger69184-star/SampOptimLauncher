"""Тесты UDP-протокола SA-MP: сборка пакетов и разбор ответов."""

from __future__ import annotations

import socket
import struct
import threading

import pytest

from sampoptim.query import (
    HEADER_LEN,
    QueryError,
    QueryTimeout,
    SampQuerier,
    ServerInfo,
    build_packet,
    build_ping_packet,
    parse_address,
    parse_info_response,
    parse_ping_response,
    parse_players_response,
    parse_rules_response,
    query_many,
)


def make_info_response(ip: str, port: int, password: bool, players: int,
                       max_players: int, hostname: str, gamemode: str,
                       language: str) -> bytes:
    """Синтетический ответ 'i' по спецификации open.mp."""
    header = b"SAMP" + socket.inet_aton(ip) + struct.pack("<H", port) + b"i"
    body = bytes([1 if password else 0]) + struct.pack("<HH", players, max_players)
    for text in (hostname, gamemode, language):
        raw = text.encode("utf-8")
        body += struct.pack("<I", len(raw)) + raw
    return header + body


def make_rules_response(ip: str, port: int, rules: dict[str, str]) -> bytes:
    header = b"SAMP" + socket.inet_aton(ip) + struct.pack("<H", port) + b"r"
    body = struct.pack("<H", len(rules))
    for key, value in rules.items():
        k, v = key.encode(), value.encode()
        body += bytes([len(k)]) + k + bytes([len(v)]) + v
    return header + body


def make_players_response(ip: str, port: int, players: list[tuple[str, int]]) -> bytes:
    header = b"SAMP" + socket.inet_aton(ip) + struct.pack("<H", port) + b"c"
    body = struct.pack("<H", len(players))
    for name, score in players:
        raw = name.encode()
        body += bytes([len(raw)]) + raw + struct.pack("<i", score)
    return header + body


class TestParseAddress:
    def test_ip_only(self):
        assert parse_address("127.0.0.1") == ("127.0.0.1", 7777)

    def test_ip_port(self):
        assert parse_address("5.101.0.1:7778") == ("5.101.0.1", 7778)

    def test_hostname_with_port(self):
        host, port = parse_address("play.example.com:8000")
        assert host == "play.example.com" and port == 8000

    def test_empty(self):
        with pytest.raises(QueryError):
            parse_address("")

    def test_bad_port(self):
        with pytest.raises(QueryError):
            parse_address("1.2.3.4:abc")

    def test_port_range(self):
        with pytest.raises(QueryError):
            parse_address("1.2.3.4:70000")


class TestPackets:
    def test_packet_layout(self):
        packet = build_packet("192.168.1.1", 7777, b"i")
        assert packet[:4] == b"SAMP"
        assert packet[4:8] == socket.inet_aton("192.168.1.1")
        assert packet[8:10] == struct.pack("<H", 7777)
        assert packet[10:] == b"i"
        assert len(packet) == HEADER_LEN

    def test_ping_packet_has_nonce(self):
        packet = build_ping_packet("10.0.0.1", 7777, b"AAAA")
        assert packet.endswith(b"pAAAA")

    def test_bad_ip(self):
        with pytest.raises(QueryError):
            build_packet("not-an-ip", 7777, b"i")

    def test_bad_opcode(self):
        with pytest.raises(QueryError):
            build_packet("1.2.3.4", 7777, b"ii")


class TestResponses:
    def test_info_roundtrip(self):
        data = make_info_response("1.2.3.4", 7777, True, 42, 100,
                                  "Мой сервер RP", "Grand Larceny", "Russian")
        parsed = parse_info_response(data, "1.2.3.4", 7777)
        assert parsed["password"] is True
        assert parsed["players"] == 42
        assert parsed["max_players"] == 100
        assert parsed["hostname"] == "Мой сервер RP"
        assert parsed["gamemode"] == "Grand Larceny"
        assert parsed["language"] == "Russian"

    def test_info_rejects_wrong_header(self):
        data = make_info_response("1.2.3.4", 7777, False, 1, 5, "a", "b", "c")
        with pytest.raises(QueryError):
            parse_info_response(data, "5.6.7.8", 7777)

    def test_info_rejects_truncated(self):
        data = make_info_response("1.2.3.4", 7777, False, 1, 5, "abcd", "ef", "gh")
        with pytest.raises(QueryError):
            parse_info_response(data[:HEADER_LEN + 3], "1.2.3.4", 7777)

    def test_rules_roundtrip(self):
        data = make_rules_response("1.2.3.4", 7777, {"version": "0.3.7-R2",
                                                     "mapname": "San Andreas"})
        rules = parse_rules_response(data, "1.2.3.4", 7777)
        assert rules["version"] == "0.3.7-R2"
        assert rules["mapname"] == "San Andreas"

    def test_players_roundtrip(self):
        data = make_players_response("1.2.3.4", 7777, [("Игрок", 10), ("Player2", -3)])
        players = parse_players_response(data, "1.2.3.4", 7777)
        assert players[0]["name"] == "Игрок"
        assert players[0]["score"] == 10
        assert players[1]["score"] == -3

    def test_ping_nonce(self):
        header = b"SAMP" + socket.inet_aton("1.2.3.4") + struct.pack("<H", 7777) + b"p"
        parse_ping_response(header + b"TEST", "1.2.3.4", 7777, b"TEST")
        with pytest.raises(QueryError):
            parse_ping_response(header + b"NOPE", "1.2.3.4", 7777, b"TEST")


class TestLiveQuerier:
    """Опрос настоящего (синтетического) UDP-сервера в песочнице."""

    def test_full_query_against_fake_server(self):
        ip, port = "127.0.0.1", 17777
        stop = threading.Event()

        def server() -> None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind((ip, port))
            sock.settimeout(0.2)
            try:
                while not stop.is_set():
                    try:
                        data, addr = sock.recvfrom(1024)
                    except TimeoutError:
                        continue
                    if data[:4] != b"SAMP" or len(data) < 11:
                        continue
                    opcode = data[10:11]
                    if opcode == b"i":
                        resp = make_info_response(ip, port, False, 7, 50,
                                                  "Test Server", "dm", "English")
                    elif opcode == b"r":
                        resp = make_rules_response(ip, port, {"version": "0.3.7-R2"})
                    elif opcode == b"p":
                        resp = data[:11] + data[11:15]
                    else:
                        continue
                    sock.sendto(resp, addr)
            finally:
                sock.close()

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        try:
            info = SampQuerier(timeout=2.0).full_query(ip, port)
            assert info.online is True
            assert info.hostname == "Test Server"
            assert info.players == 7
            assert info.max_players == 50
            assert info.ping >= 1
            assert info.version == "0.3.7-R2"
        finally:
            stop.set()
            thread.join(timeout=2)

    def test_timeout_raises(self):
        # Порт, на котором никто не слушает.
        with pytest.raises(QueryTimeout):
            SampQuerier(timeout=0.3).ping("127.0.0.1", 9)

    def test_query_many_handles_down(self):
        results = query_many([("127.0.0.1", 9)], timeout=0.2)
        assert results == [None]


class TestServerInfo:
    def test_roundtrip_dict(self):
        info = ServerInfo(ip="1.1.1.1", port=7777, hostname="X", players=3,
                          max_players=10, password=True, ping=55, online=True)
        again = ServerInfo.from_dict(info.to_dict())
        assert again.key == info.key
        assert again.hostname == "X"
        assert again.password is True
        assert again.ping == 55

    def test_from_dict_bad_values(self):
        info = ServerInfo.from_dict({"ip": "2.2.2.2", "port": "not-a-number",
                                     "players": "oops", "ping": "x"})
        assert info.port == 7777
        assert info.players == 0
        assert info.ping == -1

    def test_address_and_key(self):
        info = ServerInfo(ip="10.0.0.5", port=8001)
        assert info.address == "10.0.0.5:8001"
        assert info.key == "10.0.0.5:8001"
