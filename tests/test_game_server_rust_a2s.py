import asyncio
import socket
import struct

import pytest

from orinoco.game_servers.a2s import A2SProtocolError
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint
from orinoco.game_servers.rust_a2s import (
    A2S_INFO_REQUEST,
    A2SQueryTimeout,
    A2SRateLimited,
    A2SUnsafeEndpoint,
    RustA2SInfoClient,
)


def _cstring(value: str) -> bytes:
    return value.encode("utf-8") + b"\x00"


def _info_packet(*, game_id=252490, players=5, maximum=100):
    body = (
        b"\xff\xff\xff\xff\x49"
        + bytes([17])
        + _cstring("untrusted server name")
        + _cstring("procedural map")
        + _cstring("rust")
        + _cstring("Rust")
        + struct.pack("<H", 730)
        + bytes([players, maximum, 0])
        + b"dl"
        + bytes([0, 1])
        + _cstring("untrusted server version")
    )
    if game_id is not None:
        body += b"\x01" + struct.pack("<Q", game_id)
    return body


def _endpoint():
    return ApprovedGameEndpoint(
        tenant_id="42",
        resource_id="srvRust123",
        hostname="8.8.8.8",
        port=28015,
        approval_id="operator-approved-rust-a2s",
        protocol="valve-a2s-info",
        transport="udp",
    )


def _record(address="8.8.8.8", family=socket.AF_INET):
    sockaddr = (address, 28015) if family == socket.AF_INET else (address, 28015, 0, 0)
    return (family, socket.SOCK_DGRAM, socket.IPPROTO_UDP, "", sockaddr)


class FakeSocket:
    def __init__(self, *args):
        self.args = args
        self.connected = None
        self.closed = False
        self.blocking = None

    def setblocking(self, value):
        self.blocking = value

    def connect(self, address):
        self.connected = address

    def close(self):
        self.closed = True


@pytest.mark.anyio
async def test_queries_pinned_public_udp_endpoint_and_returns_only_numeric_facts(monkeypatch):
    sock = FakeSocket()
    sends = []
    loop = asyncio.get_running_loop()

    async def send(_sock, data, address):
        assert address == ("8.8.8.8", 28015)
        sends.append(data)

    async def receive(_sock, size):
        assert size == 4097
        return _info_packet()

    monkeypatch.setattr(loop, "sock_sendto", send)
    monkeypatch.setattr(loop, "sock_recv", receive)

    async def resolve(host, port):
        assert (host, port) == ("8.8.8.8", 28015)
        return [_record()]

    client = RustA2SInfoClient(
        getaddrinfo=resolve,
        socket_factory=lambda *args: sock,
        min_interval_seconds=0,
    )
    status = await client.query(_endpoint())

    assert sock.connected == ("8.8.8.8", 28015)
    assert sock.closed is True
    assert sends == [A2S_INFO_REQUEST]
    assert status.app_id == 730
    assert status.game_id == 252490
    assert status.players_online == 5
    assert status.players_max == 100
    assert status.bots == 0
    assert not hasattr(status, "server_name")
    assert not hasattr(status, "version")


@pytest.mark.anyio
async def test_performs_exactly_one_challenge_retry_on_same_connected_socket(monkeypatch):
    sock = FakeSocket()
    sends = []
    responses = [
        b"\xff\xff\xff\xff\x41\x11\x22\x33\x44",
        _info_packet(),
    ]
    loop = asyncio.get_running_loop()

    async def send(_sock, data, address):
        assert address == ("8.8.8.8", 28015)
        sends.append(data)

    async def receive(_sock, size):
        return responses.pop(0)

    monkeypatch.setattr(loop, "sock_sendto", send)
    monkeypatch.setattr(loop, "sock_recv", receive)

    async def resolve(host, port):
        return [_record()]

    client = RustA2SInfoClient(
        getaddrinfo=resolve,
        socket_factory=lambda *args: sock,
        min_interval_seconds=0,
    )
    result = await client.query(_endpoint())

    assert result.game_id == 252490
    assert sends == [
        A2S_INFO_REQUEST,
        A2S_INFO_REQUEST + b"\x11\x22\x33\x44",
    ]
    assert sock.closed is True


@pytest.mark.anyio
async def test_rejects_second_challenge_without_retry_loop(monkeypatch):
    sock = FakeSocket()
    loop = asyncio.get_running_loop()
    challenge = b"\xff\xff\xff\xff\x41\x11\x22\x33\x44"

    async def send(_sock, data, address):
        assert address == ("8.8.8.8", 28015)
        return None

    async def receive(_sock, size):
        return challenge

    monkeypatch.setattr(loop, "sock_sendto", send)
    monkeypatch.setattr(loop, "sock_recv", receive)

    async def resolve(host, port):
        return [_record()]

    client = RustA2SInfoClient(
        getaddrinfo=resolve,
        socket_factory=lambda *args: sock,
        min_interval_seconds=0,
    )
    with pytest.raises(A2SProtocolError, match="more than one challenge"):
        await client.query(_endpoint())
    assert sock.closed is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "records",
    [
        [_record("127.0.0.1")],
        [_record("8.8.8.8"), _record("10.0.0.1")],
        [_record("::1", socket.AF_INET6)],
    ],
)
async def test_rejects_private_or_mixed_dns_answers_before_socket_creation(records):
    created = []

    async def resolve(host, port):
        return records

    client = RustA2SInfoClient(
        getaddrinfo=resolve,
        socket_factory=lambda *args: created.append(args),
        min_interval_seconds=0,
    )
    with pytest.raises(A2SUnsafeEndpoint):
        await client.query(_endpoint())
    assert created == []


@pytest.mark.anyio
async def test_rejects_oversized_response_and_closes_socket(monkeypatch):
    sock = FakeSocket()
    loop = asyncio.get_running_loop()

    async def send(_sock, data, address):
        assert address == ("8.8.8.8", 28015)
        return None

    async def receive(_sock, size):
        return b"x" * size

    monkeypatch.setattr(loop, "sock_sendto", send)
    monkeypatch.setattr(loop, "sock_recv", receive)

    async def resolve(host, port):
        return [_record()]

    client = RustA2SInfoClient(
        getaddrinfo=resolve,
        socket_factory=lambda *args: sock,
        min_interval_seconds=0,
    )
    with pytest.raises(A2SProtocolError, match="packet limit"):
        await client.query(_endpoint())
    assert sock.closed is True


@pytest.mark.anyio
async def test_rate_limits_same_tenant_server_and_approval():
    async def resolve(host, port):
        return [_record()]

    client = RustA2SInfoClient(
        getaddrinfo=resolve,
        min_interval_seconds=60,
    )
    await client._admit_target(_endpoint())
    with pytest.raises(A2SRateLimited):
        await client._admit_target(_endpoint())
    replacement_approval = ApprovedGameEndpoint(
        tenant_id="42",
        resource_id="srvRust123",
        hostname="8.8.8.8",
        port=28015,
        approval_id="replacement-approval",
        protocol="valve-a2s-info",
        transport="udp",
    )
    with pytest.raises(A2SRateLimited):
        await client._admit_target(replacement_approval)


@pytest.mark.anyio
async def test_rejects_non_approved_endpoint_objects():
    client = RustA2SInfoClient()
    with pytest.raises(TypeError, match="ApprovedGameEndpoint"):
        await client.query(("8.8.8.8", 28015))


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("protocol", "transport"),
    [("minecraft-java-status", "tcp"), ("raknet-unconnected-ping", "udp"), (None, None)],
)
async def test_rejects_non_rust_or_unscoped_approvals(protocol, transport):
    endpoint = ApprovedGameEndpoint(
        tenant_id="42",
        resource_id="srvRust123",
        hostname="8.8.8.8",
        port=28015,
        approval_id="some-other-approval",
        protocol=protocol,
        transport=transport,
    )
    client = RustA2SInfoClient(min_interval_seconds=0)
    with pytest.raises(PermissionError, match="Rust Valve A2S UDP"):
        await client.query(endpoint)
