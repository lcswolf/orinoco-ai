"""Bounded Source RCON packet framing primitives.

This module deliberately contains no network connection or command execution.
The transport layer must enforce operator-approved endpoints, timeouts and
credential handling before these primitives are used.
"""
from __future__ import annotations

import struct

MIN_PACKET_LENGTH = 10
MAX_PACKET_LENGTH = 4096
SERVERDATA_EXECCOMMAND = 2
SERVERDATA_AUTH = 3
SERVERDATA_RESPONSE_VALUE = 0
SERVERDATA_AUTH_RESPONSE = 2


class RconProtocolError(ValueError):
    """Raised when an RCON packet is malformed or outside configured bounds."""


def encode_packet(request_id: int, packet_type: int, payload: str) -> bytes:
    """Encode one Source RCON packet using little-endian signed integers."""
    if not isinstance(request_id, int) or isinstance(request_id, bool):
        raise RconProtocolError("Invalid RCON request identifier.")
    if not isinstance(packet_type, int) or isinstance(packet_type, bool):
        raise RconProtocolError("Invalid RCON packet type.")
    if packet_type not in {SERVERDATA_EXECCOMMAND, SERVERDATA_AUTH}:
        raise RconProtocolError("Unsupported RCON packet type.")
    if not isinstance(payload, str) or not payload or "\x00" in payload:
        raise RconProtocolError("Invalid RCON payload.")
    try:
        body = payload.encode("utf-8")
        header = struct.pack("<ii", request_id, packet_type)
    except (UnicodeEncodeError, struct.error):
        raise RconProtocolError("Invalid RCON packet fields.") from None
    packet_body = header + body + b"\x00\x00"
    if len(packet_body) < MIN_PACKET_LENGTH or len(packet_body) > MAX_PACKET_LENGTH:
        raise RconProtocolError("RCON packet exceeds the permitted size.")
    return struct.pack("<i", len(packet_body)) + packet_body


def decode_packet(packet: bytes) -> tuple[int, int, str]:
    """Decode a complete length-prefixed Source RCON packet."""
    if not isinstance(packet, bytes) or len(packet) < 4 + MIN_PACKET_LENGTH:
        raise RconProtocolError("RCON packet is incomplete.")
    (declared_length,) = struct.unpack("<i", packet[:4])
    if declared_length < MIN_PACKET_LENGTH or declared_length > MAX_PACKET_LENGTH:
        raise RconProtocolError("RCON packet length is outside permitted bounds.")
    if len(packet) != declared_length + 4:
        raise RconProtocolError("RCON packet length does not match its frame.")
    request_id, packet_type = struct.unpack("<ii", packet[4:12])
    if packet[-2:] != b"\x00\x00":
        raise RconProtocolError("RCON packet terminator is invalid.")
    try:
        payload = packet[12:-2].decode("utf-8")
    except UnicodeDecodeError:
        payload = packet[12:-2].decode("latin-1")
    return request_id, packet_type, payload
