"""Offline transport tests for safe manual Minecraft Java checks."""
import json
import socket

import pytest

from orinoco.game_servers.minecraft_java import (
    MinecraftJavaStatusClient,
    UnsafeGameEndpoint,
    encode_varint,
)
from orinoco.game_servers.query import decode_varint


def _address_record(address, port=25565):
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port))


@pytest.mark.anyio
async def test_manual_query_rejects_private_address_before_opening_socket(monkeypatch):
    client = MinecraftJavaStatusClient()
    async def resolve(_hostname, _port):
        return [_address_record("127.0.0.1")]
    monkeypatch.setattr(client, "_getaddrinfo", resolve)

    async def unexpected_connect(**_kwargs):
        raise AssertionError("private targets must be blocked before socket creation")
    monkeypatch.setattr("orinoco.game_servers.minecraft_java.asyncio.open_connection", unexpected_connect)

    with pytest.raises(UnsafeGameEndpoint):
        await client.query_manual(
            authenticated_user_id=42, hostname="localhost", port=25565
        )


@pytest.mark.anyio
async def test_manual_query_rejects_mixed_public_and_private_dns_answers(monkeypatch):
    client = MinecraftJavaStatusClient()
    async def resolve(_hostname, _port):
        return [_address_record("8.8.8.8"), _address_record("10.0.0.5")]
    monkeypatch.setattr(client, "_getaddrinfo", resolve)

    with pytest.raises(UnsafeGameEndpoint):
        await client.query_manual(
            authenticated_user_id=42, hostname="mixed.example.net", port=25565
        )


@pytest.mark.anyio
async def test_manual_query_pins_validated_public_dns_address(monkeypatch):
    client = MinecraftJavaStatusClient(min_interval_seconds=0)
    async def resolve(hostname, _port):
        assert hostname == "node.example.net"
        return [_address_record("8.8.8.8")]
    monkeypatch.setattr(client, "_getaddrinfo", resolve)

    status_json = json.dumps({
        "version": {"name": "1.21.4"},
        "players": {"max": 20, "online": 3},
    }).encode("utf-8")
    body = encode_varint(0) + encode_varint(len(status_json)) + status_json
    frame = encode_varint(len(body)) + body

    class FakeReader:
        def __init__(self):
            self.data = bytearray(frame)
        async def readexactly(self, size):
            if len(self.data) < size:
                raise AssertionError("unexpected read size")
            result = bytes(self.data[:size])
            del self.data[:size]
            return result

    class FakeWriter:
        def __init__(self):
            self.writes = []
        def write(self, value):
            self.writes.append(value)
        async def drain(self):
            return None
        def close(self):
            return None
        async def wait_closed(self):
            return None

    reader = FakeReader()
    writer = FakeWriter()
    connected = {}
    async def open_connection(**kwargs):
        connected.update(kwargs)
        return reader, writer
    monkeypatch.setattr(
        "orinoco.game_servers.minecraft_java.asyncio.open_connection",
        open_connection,
    )

    result = await client.query_manual(
        authenticated_user_id=42,
        hostname="play.example.net",
        port=25570,
        connect_hostname="node.example.net",
    )

    assert connected["host"] == "8.8.8.8"
    assert connected["port"] == 25570
    assert connected["family"] == socket.AF_INET
    frame_length, frame_offset = decode_varint(writer.writes[0])
    handshake = writer.writes[0][frame_offset:frame_offset + frame_length]
    packet_id, offset = decode_varint(handshake)
    _protocol_version, offset = decode_varint(handshake, offset)
    hostname_length, offset = decode_varint(handshake, offset)
    handshake_hostname = handshake[offset:offset + hostname_length].decode("utf-8")
    offset += hostname_length
    handshake_port = int.from_bytes(handshake[offset:offset + 2], "big")
    assert packet_id == 0
    assert handshake_hostname == "play.example.net"
    assert handshake_port == 25570
    assert result.players_online == 3
    assert result.players_max == 20


@pytest.mark.anyio
async def test_manual_query_requires_authenticated_user_and_valid_port():
    client = MinecraftJavaStatusClient()
    with pytest.raises(PermissionError, match="authenticated"):
        await client.query_manual(
            authenticated_user_id=0, hostname="play.example.net"
        )
    with pytest.raises(UnsafeGameEndpoint, match="port"):
        await client.query_manual(
            authenticated_user_id=42, hostname="play.example.net", port=65536
        )
