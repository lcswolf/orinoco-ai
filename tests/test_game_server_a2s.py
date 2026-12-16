import struct

import pytest

from orinoco.game_servers.a2s import (
    A2SChallengeRequired,
    A2SProtocolError,
    parse_a2s_info,
)


def _cstring(value: str) -> bytes:
    return value.encode("utf-8") + b"\x00"


def _packet(*, players=4, maximum=32, edf=0, tail=b"", version="1.0.0"):
    body = (
        b"\xff\xff\xff\xff\x49"
        + bytes([17])
        + _cstring("Rust test server")
        + _cstring("Procedural Map")
        + _cstring("rust")
        + _cstring("Rust")
        + struct.pack("<H", 730)
        + bytes([players, maximum, 0])
        + b"dl"
        + bytes([0, 1])
        + _cstring(version)
    )
    if edf:
        body += bytes([edf]) + tail
    return body


def test_parses_minimal_a2s_info_response():
    info = parse_a2s_info(_packet())

    assert info.protocol == 17
    assert info.server_name == "Rust test server"
    assert info.map_name == "Procedural Map"
    assert info.game_directory == "rust"
    assert info.game_description == "Rust"
    assert info.app_id == 730
    assert info.players == 4
    assert info.max_players == 32
    assert info.server_type == "d"
    assert info.environment == "l"
    assert info.vac_secure is True
    assert info.version == "1.0.0"
    assert info.game_port is None


def test_parses_all_supported_optional_edf_fields():
    tail = (
        struct.pack("<H", 28015)
        + struct.pack("<Q", 123456789)
        + struct.pack("<H", 28016)
        + _cstring("Source TV")
        + _cstring("rust,vanilla")
        + struct.pack("<Q", 730)
    )
    info = parse_a2s_info(_packet(edf=0xF1, tail=tail))

    assert info.game_port == 28015
    assert info.steam_id == 123456789
    assert info.source_tv_port == 28016
    assert info.source_tv_name == "Source TV"
    assert info.keywords == "rust,vanilla"
    assert info.game_id == 730


@pytest.mark.parametrize(
    "packet",
    [
        b"",
        b"short",
        b"\x00\x00\x00\x00\x49",
        b"\xff\xff\xff\xff\x55",
        b"\xff\xff\xff\xfe" + b"\x00" * 20,
    ],
)
def test_rejects_invalid_header_response_type_and_split_packets(packet):
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(packet)


def test_challenge_is_reported_separately():
    with pytest.raises(A2SChallengeRequired):
        parse_a2s_info(b"\xff\xff\xff\xff\x41\x01\x02\x03\x04")


def test_rejects_truncated_response():
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(_packet()[:-2])


def test_rejects_unterminated_and_oversized_strings():
    base = b"\xff\xff\xff\xff\x49\x11"
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(base + b"A" * 257)
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(base + b"A" * 257 + b"\x00")

def test_rejects_inconsistent_player_counts():
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(_packet(players=33, maximum=32))


def test_rejects_unknown_edf_flags_and_trailing_bytes():
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(_packet(edf=0x02))
    valid_edf = _packet(edf=0x80, tail=struct.pack("<H", 28015))
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(valid_edf + b"\x00")

def test_rejects_invalid_utf8():
    packet = (
        b"\xff\xff\xff\xff\x49\x11"
        + b"\xff\x00"
    )
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(packet)


def test_rejects_packet_over_limit():
    with pytest.raises(A2SProtocolError):
        parse_a2s_info(b"\xff\xff\xff\xff\x49" + b"x" * 4096)
