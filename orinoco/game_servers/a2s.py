"""Offline Valve A2S_INFO response parser.

This module parses one bounded, unsplit Source/Valve server-info datagram.
It performs no DNS lookup, socket operation, challenge exchange or endpoint
selection. Network transport and customer authorization live elsewhere.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_A2S_PACKET_BYTES = 4096
A2S_HEADER = b"\xff\xff\xff\xff"
S2A_INFO = 0x49
S2A_CHALLENGE = 0x41

# A2S_INFO EDF bits defined by the Source protocol.
EDF_GAME_PORT = 0x80
EDF_STEAM_ID = 0x10
EDF_SOURCE_TV = 0x40
EDF_KEYWORDS = 0x20
EDF_GAME_ID = 0x01
KNOWN_EDF_FLAGS = EDF_GAME_PORT | EDF_STEAM_ID | EDF_SOURCE_TV | EDF_KEYWORDS | EDF_GAME_ID


class A2SProtocolError(ValueError):
    """Raised when an A2S datagram is malformed or outside permitted bounds."""


class A2SChallengeRequired(A2SProtocolError):
    """The server requested a challenge exchange not handled by this parser."""


@dataclass(frozen=True, slots=True)
class A2SInfo:
    """Bounded A2S_INFO fields; strings remain untrusted server-supplied data."""

    protocol: int
    server_name: str
    map_name: str
    game_directory: str
    game_description: str
    app_id: int
    players: int
    max_players: int
    bots: int
    server_type: str
    environment: str
    visibility: int
    vac_secure: bool
    version: str
    game_port: int | None = None
    steam_id: int | None = None
    source_tv_port: int | None = None
    source_tv_name: str | None = None
    keywords: str | None = None
    game_id: int | None = None


class _Reader:
    """Small cursor over one already size-checked datagram."""

    def __init__(self, data: bytes, offset: int) -> None:
        self.data = data
        self.offset = offset

    def take(self, size: int) -> bytes:
        if not isinstance(size, int) or size < 0 or self.offset + size > len(self.data):
            raise A2SProtocolError("A2S response ended unexpectedly.")
        value = self.data[self.offset : self.offset + size]
        self.offset += size
        return value

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return int.from_bytes(self.take(2), "little")

    def u64(self) -> int:
        return int.from_bytes(self.take(8), "little")

    def cstring(self, *, max_bytes: int = 256) -> str:
        end = self.data.find(b"\\x00", self.offset)
        if end < 0:
            raise A2SProtocolError("A2S response contains an unterminated string.")
        raw = self.data[self.offset:end]
        if len(raw) > max_bytes:
            raise A2SProtocolError("A2S response string exceeds the permitted size.")
        self.offset = end + 1
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise A2SProtocolError("A2S response contains invalid UTF-8.") from None


def parse_a2s_info(packet: bytes) -> A2SInfo:
    """Parse a single A2S_INFO response; split packets/challenges fail closed."""
    if not isinstance(packet, bytes) or not packet or len(packet) > MAX_A2S_PACKET_BYTES:
        raise A2SProtocolError("A2S packet is empty or too large.")
    if len(packet) < 5 or packet[:4] != A2S_HEADER:
        raise A2SProtocolError("A2S response header is invalid.")

    response_type = packet[4]
    if response_type == S2A_CHALLENGE:
        raise A2SChallengeRequired("A2S challenge exchange is required.")
    if response_type != S2A_INFO:
        # Split packet headers begin with 0xFFFFFFFE and are intentionally
        # unsupported in this first parser slice.
        raise A2SProtocolError("Unsupported A2S response type.")

    reader = _Reader(packet, 5)
    protocol = reader.u8()
    server_name = reader.cstring(max_bytes=256)
    map_name = reader.cstring(max_bytes=128)
    game_directory = reader.cstring(max_bytes=64)
    game_description = reader.cstring(max_bytes=128)
    app_id = reader.u16()
    players = reader.u8()
    max_players = reader.u8()
    bots = reader.u8()
    server_type_raw = reader.u8()
    environment_raw = reader.u8()
    visibility = reader.u8()
    vac_secure_raw = reader.u8()
    version = reader.cstring(max_bytes=64)

    if players > max_players or bots > 255:
        raise A2SProtocolError("A2S player counts are inconsistent.")
    if server_type_raw not in (ord("d"), ord("l"), ord("p")):
        raise A2SProtocolError("A2S server type is invalid.")
    if environment_raw not in (ord("l"), ord("w"), ord("m")):
        raise A2SProtocolError("A2S environment is invalid.")
    if visibility not in (0, 1) or vac_secure_raw not in (0, 1):
        raise A2SProtocolError("A2S visibility or VAC flag is invalid.")

    game_port = None
    steam_id = None
    source_tv_port = None
    source_tv_name = None
    keywords = None
    game_id = None

    if reader.offset < len(packet):
        edf = reader.u8()
        if edf & ~KNOWN_EDF_FLAGS:
            raise A2SProtocolError("A2S response contains unsupported EDF flags.")
        if edf & EDF_GAME_PORT:
            game_port = reader.u16()
        if edf & EDF_STEAM_ID:
            steam_id = reader.u64()
        if edf & EDF_SOURCE_TV:
            source_tv_port = reader.u16()
            source_tv_name = reader.cstring(max_bytes=256)
        if edf & EDF_KEYWORDS:
            keywords = reader.cstring(max_bytes=512)
        if edf & EDF_GAME_ID:
            game_id = reader.u64()

    if reader.offset != len(packet):
        raise A2SProtocolError("A2S response contains unexpected trailing bytes.")

    return A2SInfo(
        protocol=protocol,
        server_name=server_name,
        map_name=map_name,
        game_directory=game_directory,
        game_description=game_description,
        app_id=app_id,
        players=players,
        max_players=max_players,
        bots=bots,
        server_type=chr(server_type_raw),
        environment=chr(environment_raw),
        visibility=visibility,
        vac_secure=bool(vac_secure_raw),
        version=version,
        game_port=game_port,
        steam_id=steam_id,
        source_tv_port=source_tv_port,
        source_tv_name=source_tv_name,
        keywords=keywords,
        game_id=game_id,
    )
