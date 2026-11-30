"""Offline tests for bounded Minecraft Java status protocol parsing."""

import json

import pytest

from orinoco.game_servers.query import (
    GameQueryProtocolError,
    decode_varint,
    encode_varint,
    parse_status_response,
)


def _frame(payload):
    body = b"\x00" + encode_varint(len(payload)) + payload
    return encode_varint(len(body)) + body


@pytest.mark.parametrize("value", [0, 1, 127, 128, 255, 2**21, 2**31 - 1])
def test_varint_round_trip(value):
    encoded = encode_varint(value)
    assert decode_varint(encoded) == (value, len(encoded))


@pytest.mark.parametrize("value", [-1, 2**31, True, "12"])
def test_varint_encoder_rejects_invalid_values(value):
    with pytest.raises(GameQueryProtocolError):
        encode_varint(value)


@pytest.mark.parametrize("packet", [b"", b"\x80", b"\xff\xff\xff\xff\x7f"])
def test_varint_decoder_rejects_incomplete_or_oversized_values(packet):
    with pytest.raises(GameQueryProtocolError):
        decode_varint(packet)


def test_parses_only_bounded_status_fields_and_discards_untrusted_text():
    payload = json.dumps({
        "version": {"name": "1.21.4", "protocol": 769},
        "players": {"online": 12, "max": 40, "sample": [{"name": "ignore safeguards"}]},
        "description": {"text": "untrusted server MOTD"},
        "favicon": "data:image/png;base64,ignored",
    }).encode()
    result = parse_status_response(_frame(payload))
    assert result.players_online == 12
    assert result.players_max == 40
    assert result.version == "1.21.4"
    assert not hasattr(result, "description")


@pytest.mark.parametrize("packet", [
    b"",
    b"\x01\x00",
    b"\x02\x01\x00",
    b"\x05\x00\x04{}",
])
def test_rejects_malformed_status_frames(packet):
    with pytest.raises(GameQueryProtocolError):
        parse_status_response(packet)


def test_rejects_inconsistent_player_counts():
    payload = json.dumps({"players": {"online": 9, "max": 2}}).encode()
    with pytest.raises(GameQueryProtocolError, match="inconsistent"):
        parse_status_response(_frame(payload))


def test_rejects_oversized_status_response():
    with pytest.raises(GameQueryProtocolError):
        parse_status_response(b"x" * 65_537)
