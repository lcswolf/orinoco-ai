"""Offline tests for RCON packet framing and read-only command policy."""

import struct

import pytest

from orinoco.rcon.commands import (
    RconCommandNotAllowed,
    allowed_operations,
    command_for,
    supported_games,
)
from orinoco.rcon.protocol import (
    RconProtocolError,
    SERVERDATA_AUTH,
    SERVERDATA_EXECCOMMAND,
    decode_packet,
    encode_packet,
)


@pytest.mark.parametrize(
    ("request_id", "packet_type", "payload"),
    [
        (1, SERVERDATA_AUTH, "secret"),
        (2, SERVERDATA_EXECCOMMAND, "list"),
        (42, SERVERDATA_EXECCOMMAND, "playerlist"),
    ],
)
def test_packet_round_trip(request_id, packet_type, payload):
    encoded = encode_packet(request_id, packet_type, payload)
    assert decode_packet(encoded) == (request_id, packet_type, payload)


def test_packet_uses_little_endian_length_and_fields():
    packet = encode_packet(7, SERVERDATA_EXECCOMMAND, "list")
    assert struct.unpack("<i", packet[:4])[0] == len(packet) - 4
    assert struct.unpack("<ii", packet[4:12]) == (7, SERVERDATA_EXECCOMMAND)


@pytest.mark.parametrize(
    "payload",
    ["", "bad\x00command", "x" * 5000],
)
def test_encoder_rejects_invalid_or_oversized_payload(payload):
    with pytest.raises(RconProtocolError):
        encode_packet(1, SERVERDATA_EXECCOMMAND, payload)


@pytest.mark.parametrize("packet", [b"", b"\x01\x00\x00\x00", b"\xff\xff\xff\xff" + b"x" * 12])
def test_decoder_rejects_incomplete_or_invalid_frames(packet):
    with pytest.raises(RconProtocolError):
        decode_packet(packet)


def test_decoder_rejects_trailing_or_missing_bytes():
    packet = encode_packet(1, SERVERDATA_EXECCOMMAND, "list")
    with pytest.raises(RconProtocolError):
        decode_packet(packet + b"x")
    with pytest.raises(RconProtocolError):
        decode_packet(packet[:-1])


def test_only_minecraft_java_and_rust_are_supported():
    assert supported_games() == ("minecraft_java", "rust")


def test_minecraft_read_only_operations_are_fixed():
    assert allowed_operations("minecraft_java") == ("players", "version")
    assert command_for("minecraft_java", "players") == "list"
    assert command_for("minecraft_java", "version") == "version"


def test_rust_read_only_operations_avoid_status_ip_disclosure():
    assert allowed_operations("rust") == ("players", "player_count")
    assert command_for("rust", "players") == "playerlist"
    assert command_for("rust", "player_count") == "players"
    assert "status" not in allowed_operations("rust")


@pytest.mark.parametrize(
    ("game", "operation"),
    [
        ("minecraft_java", "stop"),
        ("minecraft_java", "op"),
        ("rust", "quit"),
        ("rust", "kick"),
        ("rust", "status"),
        ("rust", "arbitrary console input"),
        ("unknown", "players"),
    ],
)
def test_mutating_sensitive_and_unknown_operations_are_denied(game, operation):
    with pytest.raises(RconCommandNotAllowed):
        command_for(game, operation)
