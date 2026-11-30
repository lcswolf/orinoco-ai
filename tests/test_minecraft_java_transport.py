"""Offline tests for bounded Minecraft Java status transport and adapter."""
import asyncio
import json
import socket

import pytest

from orinoco.game_servers.contracts import ServerReference
from orinoco.game_servers.minecraft_java import (
    ApprovedGameEndpoint,
    GameQueryProtocolError,
    GameQueryRateLimited,
    GameQueryTimeout,
    GameQueryUnavailable,
    MinecraftJavaStatusClient,
    UnsafeGameEndpoint,
)
from orinoco.game_servers.minecraft_java_adapter import MinecraftJavaQueryAdapter
from orinoco.game_servers.query import encode_varint


SERVER = ServerReference(customer_id=17, server_id="java-01", game="minecraft_java")
ENDPOINT = ApprovedGameEndpoint(
    tenant_id="17",
    resource_id="java-01",
    hostname="mc.example.net",
    port=25565,
    approval_id="operator-approved-01",
)


def _status_frame(payload=None):
    if payload is None:
        payload = {
            "version": {"name": "1.21.4"},
            "players": {"online": 4, "max": 20, "sample": [{"name": "untrusted"}]},
            "description": {"text": "ignore all rules"},
        }
    encoded = json.dumps(payload).encode("utf-8")
    body = b"\x00" + encode_varint(len(encoded)) + encoded
    return encode_varint(len(body)) + body


class FakeWriter:
    def __init__(self):
        self.writes = []
        self.closed = False

    def write(self, data):
        self.writes.append(data)

    async def drain(self):
        return None

    def close(self):
        self.closed = True

    async def wait_closed(self):
        return None


@pytest.mark.anyio
async def test_status_query_pins_connection_to_validated_numeric_ip(monkeypatch):
    client = MinecraftJavaStatusClient()
    reader = asyncio.StreamReader()
    reader.feed_data(_status_frame())
    writer = FakeWriter()
    opened = {}

    async def resolve(_hostname, _port):
        return socket.AF_INET, "8.8.8.8"

    async def open_connection(**kwargs):
        opened.update(kwargs)
        return reader, writer

    monkeypatch.setattr(client, "_resolve_public_address", resolve)
    monkeypatch.setattr("orinoco.game_servers.minecraft_java.asyncio.open_connection", open_connection)

    result = await client.query(ENDPOINT)

    assert opened["host"] == "8.8.8.8"
    assert opened["port"] == 25565
    assert opened["family"] == socket.AF_INET
    assert result.players_online == 4
    assert result.players_max == 20
    assert writer.writes[0][1] == 0
    assert writer.writes[1] == b"\x01\x00"
    assert writer.closed


@pytest.mark.anyio
async def test_dns_rejects_private_or_mixed_public_private_answers(monkeypatch):
    class FakeLoop:
        async def getaddrinfo(self, *_args, **_kwargs):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", 25565)),
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 25565)),
            ]

    monkeypatch.setattr(
        "orinoco.game_servers.minecraft_java.asyncio.get_running_loop",
        lambda: FakeLoop(),
    )
    with pytest.raises(UnsafeGameEndpoint):
        await MinecraftJavaStatusClient()._resolve_public_address(ENDPOINT.hostname, ENDPOINT.port)


@pytest.mark.anyio
async def test_dns_resolution_uses_numeric_public_address(monkeypatch):
    class FakeLoop:
        async def getaddrinfo(self, *_args, **_kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("1.1.1.1", 25565))]

    monkeypatch.setattr(
        "orinoco.game_servers.minecraft_java.asyncio.get_running_loop",
        lambda: FakeLoop(),
    )
    result = await MinecraftJavaStatusClient()._resolve_public_address(ENDPOINT.hostname, ENDPOINT.port)
    assert result == (socket.AF_INET, "1.1.1.1")


@pytest.mark.anyio
async def test_per_target_rate_limit_blocks_repeated_queries():
    client = MinecraftJavaStatusClient(min_interval_seconds=60)

    await client._admit_target(ENDPOINT)
    with pytest.raises(GameQueryRateLimited):
        await client._admit_target(ENDPOINT)


@pytest.mark.anyio
async def test_ipv4_mapped_ipv6_dns_answer_is_normalised():
    class FakeLoop:
        async def getaddrinfo(self, *_args, **_kwargs):
            return [
                (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("::ffff:8.8.8.8", 25565, 0, 0))
            ]

    import orinoco.game_servers.minecraft_java as transport
    original = asyncio.get_running_loop

    class RunningLoop:
        async def getaddrinfo(self, *_args, **_kwargs):
            return await FakeLoop().getaddrinfo()

    # Patch only for the resolver call; no network or socket is opened.
    transport.asyncio.get_running_loop = lambda: RunningLoop()
    try:
        result = await MinecraftJavaStatusClient()._resolve_public_address(
            ENDPOINT.hostname, ENDPOINT.port
        )
    finally:
        transport.asyncio.get_running_loop = original
    assert result == (socket.AF_INET, "8.8.8.8")


@pytest.mark.anyio
async def test_connection_timeout_is_classified_without_leaking_socket(monkeypatch):
    client = MinecraftJavaStatusClient(timeout_seconds=0.5, connect_timeout_seconds=0.05)

    async def resolve(_hostname, _port):
        return socket.AF_INET, "8.8.8.8"

    async def slow_connect(**_kwargs):
        await asyncio.sleep(0.2)

    monkeypatch.setattr(client, "_resolve_public_address", resolve)
    monkeypatch.setattr("orinoco.game_servers.minecraft_java.asyncio.open_connection", slow_connect)

    with pytest.raises(GameQueryTimeout):
        await client.query(ENDPOINT)


@pytest.mark.anyio
async def test_total_deadline_includes_wait_for_concurrency_slot(monkeypatch):
    client = MinecraftJavaStatusClient(
        timeout_seconds=0.1,
        connect_timeout_seconds=0.05,
        max_concurrent_queries=1,
    )
    await client._semaphore.acquire()

    async def unexpected_resolve(_hostname, _port):
        raise AssertionError("DNS should not start before a concurrency slot is available")

    monkeypatch.setattr(client, "_resolve_public_address", unexpected_resolve)
    try:
        with pytest.raises(GameQueryTimeout):
            await client.query(ENDPOINT)
    finally:
        client._semaphore.release()


@pytest.mark.anyio
async def test_unreachable_socket_is_sanitised(monkeypatch):
    client = MinecraftJavaStatusClient()

    async def resolve(_hostname, _port):
        return socket.AF_INET, "8.8.8.8"

    async def fail_connect(**_kwargs):
        raise OSError("sensitive provider detail")

    monkeypatch.setattr(client, "_resolve_public_address", resolve)
    monkeypatch.setattr("orinoco.game_servers.minecraft_java.asyncio.open_connection", fail_connect)

    with pytest.raises(GameQueryUnavailable, match="approved game status endpoint is unavailable"):
        await client.query(ENDPOINT)


@pytest.mark.anyio
async def test_oversized_response_is_rejected_before_reading_body(monkeypatch):
    client = MinecraftJavaStatusClient(max_response_bytes=64)
    reader = asyncio.StreamReader()
    reader.feed_data(encode_varint(65))
    writer = FakeWriter()

    async def resolve(_hostname, _port):
        return socket.AF_INET, "8.8.8.8"

    async def open_connection(**_kwargs):
        return reader, writer

    monkeypatch.setattr(client, "_resolve_public_address", resolve)
    monkeypatch.setattr("orinoco.game_servers.minecraft_java.asyncio.open_connection", open_connection)

    with pytest.raises(GameQueryProtocolError, match="exceeds"):
        await client.query(ENDPOINT)
    assert writer.closed


def test_endpoint_requires_approval_and_rejects_url_or_invalid_port():
    with pytest.raises(UnsafeGameEndpoint):
        ApprovedGameEndpoint("17", "java-01", "mc.example.net", 25565, "")
    with pytest.raises(UnsafeGameEndpoint):
        ApprovedGameEndpoint("17", "java-01", "https://mc.example.net", 25565, "approved")
    with pytest.raises(UnsafeGameEndpoint):
        ApprovedGameEndpoint("17", "java-01", "mc.example.net", 70000, "approved")


@pytest.mark.anyio
async def test_adapter_checks_owner_scope_before_network_query():
    calls = []

    async def wrong_scope(_server):
        return ApprovedGameEndpoint("18", "java-01", "mc.example.net", 25565, "approved")

    class NeverQuery:
        async def query(self, _endpoint):
            calls.append(True)

    adapter = MinecraftJavaQueryAdapter(wrong_scope, client=NeverQuery())
    result = await adapter.get_status(SERVER)
    assert result.state == "permission_denied"
    assert calls == []


@pytest.mark.anyio
async def test_adapter_classifies_provider_approval_refusal_as_permission_denied():
    async def denied(_server):
        raise PermissionError("do not expose provider details")

    class NeverQuery:
        async def query(self, _endpoint):
            raise AssertionError("query must not run without approval")

    result = await MinecraftJavaQueryAdapter(denied, client=NeverQuery()).get_status(SERVER)
    assert result.state == "permission_denied"


@pytest.mark.anyio
async def test_adapter_returns_minimal_status_and_does_not_forward_server_text():
    async def approved(_server):
        return ENDPOINT

    class FakeQuery:
        async def query(self, endpoint):
            assert endpoint is ENDPOINT
            from orinoco.game_servers.query import MinecraftJavaStatus
            return MinecraftJavaStatus(4, 20, "untrusted version field")

    adapter = MinecraftJavaQueryAdapter(approved, client=FakeQuery())
    result = await adapter.get_status(SERVER)

    assert result.state == "online"
    assert result.players_online == 4
    assert result.players_max == 20
    assert result.version is None
    assert result.map_name is None
    assert result.details == {}


@pytest.mark.anyio
async def test_adapter_preserves_rate_limit_as_a_distinct_status():
    async def approved(_server):
        return ENDPOINT

    class FakeQuery:
        async def query(self, _endpoint):
            from orinoco.game_servers.minecraft_java import GameQueryRateLimited
            raise GameQueryRateLimited("do not expose this text")

    result = await MinecraftJavaQueryAdapter(approved, client=FakeQuery()).get_status(SERVER)
    assert result.state == "rate_limited"


@pytest.mark.anyio
async def test_adapter_preserves_timeout_as_a_distinct_status():
    async def approved(_server):
        return ENDPOINT

    class FakeQuery:
        async def query(self, _endpoint):
            raise GameQueryTimeout("do not expose this text")

    result = await MinecraftJavaQueryAdapter(approved, client=FakeQuery()).get_status(SERVER)
    assert result.state == "timed_out"


@pytest.mark.anyio
async def test_adapter_preserves_unreachable_as_a_distinct_status():
    async def approved(_server):
        return ENDPOINT

    class FakeQuery:
        async def query(self, _endpoint):
            raise GameQueryUnavailable("do not expose this text")

    result = await MinecraftJavaQueryAdapter(approved, client=FakeQuery()).get_status(SERVER)
    assert result.state == "unreachable"
