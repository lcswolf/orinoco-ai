"""Offline Minecraft Java Server List Ping response primitives.

This module parses bounded protocol frames only. It opens no sockets and
accepts no hostnames, addresses, ports or credentials.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

MAX_STATUS_PACKET = 65_536
MAX_VARINT_BYTES = 5
STATUS_RESPONSE_PACKET_ID = 0


class GameQueryProtocolError(ValueError):
    """Raised when a game-query response is malformed or exceeds bounds."""


@dataclass(frozen=True, slots=True)
class MinecraftJavaStatus:
    """Small, bounded subset of a Java status response."""

    players_online: int | None
    players_max: int | None
    version: str | None


def encode_varint(value: int) -> bytes:
    """Encode a non-negative 32-bit Minecraft VarInt."""
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0x7FFFFFFF:
        raise GameQueryProtocolError("Invalid Minecraft VarInt.")
    encoded = bytearray()
    while True:
        part = value & 0x7F
        value >>= 7
        if value:
            encoded.append(part | 0x80)
        else:
            encoded.append(part)
            return bytes(encoded)


def decode_varint(data: bytes, offset: int = 0) -> tuple[int, int]:
    """Decode a bounded Minecraft VarInt and return (value, next offset)."""
    if not isinstance(data, bytes) or not isinstance(offset, int) or isinstance(offset, bool):
        raise GameQueryProtocolError("Invalid Minecraft VarInt input.")
    if offset < 0 or offset >= len(data):
        raise GameQueryProtocolError("Minecraft VarInt is incomplete.")
    value = 0
    for index in range(MAX_VARINT_BYTES):
        position = offset + index
        if position >= len(data):
            raise GameQueryProtocolError("Minecraft VarInt is incomplete.")
        byte = data[position]
        value |= (byte & 0x7F) << (7 * index)
        if not byte & 0x80:
            if value > 0x7FFFFFFF:
                raise GameQueryProtocolError("Minecraft VarInt exceeds the permitted range.")
            return value, position + 1
    raise GameQueryProtocolError("Minecraft VarInt is too long.")


def parse_status_response(packet: bytes) -> MinecraftJavaStatus:
    """Parse one complete Java status response frame without trusting its fields."""
    if not isinstance(packet, bytes) or not packet or len(packet) > MAX_STATUS_PACKET:
        raise GameQueryProtocolError("Minecraft status packet is empty or too large.")
    frame_length, body_offset = decode_varint(packet)
    if frame_length != len(packet) - body_offset:
        raise GameQueryProtocolError("Minecraft status frame length does not match.")
    packet_id, offset = decode_varint(packet, body_offset)
    if packet_id != STATUS_RESPONSE_PACKET_ID:
        raise GameQueryProtocolError("Unexpected Minecraft status packet identifier.")
    json_length, offset = decode_varint(packet, offset)
    if json_length <= 0 or json_length > MAX_STATUS_PACKET or offset + json_length != len(packet):
        raise GameQueryProtocolError("Minecraft status JSON length is invalid.")
    try:
        payload: Any = json.loads(packet[offset:].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise GameQueryProtocolError("Minecraft status JSON is invalid.") from None
    if not isinstance(payload, dict):
        raise GameQueryProtocolError("Minecraft status response must be an object.")

    players = payload.get("players")
    online = maximum = None
    if isinstance(players, dict):
        raw_online, raw_max = players.get("online"), players.get("max")
        if isinstance(raw_online, int) and not isinstance(raw_online, bool) and 0 <= raw_online <= 1_000_000:
            online = raw_online
        if isinstance(raw_max, int) and not isinstance(raw_max, bool) and 0 <= raw_max <= 1_000_000:
            maximum = raw_max
        if online is not None and maximum is not None and online > maximum:
            raise GameQueryProtocolError("Minecraft player counts are inconsistent.")

    version = payload.get("version")
    version_name = version.get("name") if isinstance(version, dict) else None
    if not isinstance(version_name, str) or not version_name or len(version_name) > 64:
        version_name = None

    # Deliberately discard description, sample player names, favicon and all
    # other provider-controlled text; they are not needed for basic telemetry.
    return MinecraftJavaStatus(
        players_online=online,
        players_max=maximum,
        version=version_name,
    )
