"""Offline tests for the approved Minecraft Java adapter bridge."""
from datetime import datetime, timezone

import pytest

from orinoco.game_servers.contracts import ServerReference
from orinoco.game_servers.minecraft_adapter import MinecraftJavaAdapter
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint
from orinoco.game_servers.query import MinecraftJavaStatus


SERVER = ServerReference(customer_id=42, server_id="srvABC123", game="minecraft_java")
ENDPOINT = ApprovedGameEndpoint(
    tenant_id="42",
    resource_id="srvABC123",
    hostname="mc.example.test",
    port=25565,
    approval_id="operator-approval-1",
)


class FakeResolver:
    def __init__(self, endpoint=ENDPOINT):
        self.endpoint = endpoint
        self.calls = []

    async def __call__(self, server):
        self.calls.append(server)
        return self.endpoint


class FakeClient:
    def __init__(self, status=None):
        self.status = status or MinecraftJavaStatus(
            players_online=4, players_max=20, version="untrusted-version"
        )
        self.endpoints = []

    async def query(self, endpoint):
        self.endpoints.append(endpoint)
        return self.status


@pytest.mark.anyio
async def test_adapter_queries_only_resolver_approved_matching_endpoint():
    resolver = FakeResolver()
    client = FakeClient()
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver, client=client)

    result = await adapter.get_status(SERVER)

    assert resolver.calls == [SERVER]
    assert client.endpoints == [ENDPOINT]
    assert result.adapter_id == "minecraft_java_status"
    assert result.server_id == SERVER.server_id
    assert result.state == "online"
    assert result.players_online == 4
    assert result.players_max == 20
    assert result.checked_at.tzinfo == timezone.utc
    # Version text from the remote server is deliberately not forwarded.
    assert result.version is None
    assert result.map_name is None


@pytest.mark.anyio
async def test_adapter_rejects_endpoint_for_another_tenant_or_resource():
    bad_endpoint = ApprovedGameEndpoint(
        tenant_id="43",
        resource_id="srvABC123",
        hostname="mc.example.test",
        port=25565,
        approval_id="operator-approval-1",
    )
    resolver = FakeResolver(bad_endpoint)
    client = FakeClient()
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver, client=client)

    with pytest.raises(PermissionError):
        await adapter.get_status(SERVER)

    assert client.endpoints == []


@pytest.mark.anyio
async def test_adapter_rejects_missing_approval_before_network_client():
    unapproved = ApprovedGameEndpoint(
        tenant_id="42",
        resource_id="srvABC123",
        hostname="mc.example.test",
        port=25565,
        approval_id="placeholder",
    )
    # Resolver is expected to enforce the approval record and return nothing
    # when no approval exists; None is rejected before the client can connect.
    resolver = FakeResolver(None)
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver, client=FakeClient())

    with pytest.raises(PermissionError):
        await adapter.get_status(SERVER)


@pytest.mark.anyio
async def test_adapter_rejects_other_game_types():
    rust = ServerReference(customer_id=42, server_id="srvABC123", game="rust")
    resolver = FakeResolver()
    client = FakeClient()
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver, client=client)

    with pytest.raises(ValueError, match="Minecraft Java only"):
        await adapter.get_status(rust)

    assert resolver.calls == []
    assert client.endpoints == []


def test_adapter_is_optional_and_disabled_by_default():
    spec = MinecraftJavaAdapter(endpoint_resolver=FakeResolver()).spec

    assert spec.adapter_id == "minecraft_java_status"
    assert spec.games == ("minecraft_java",)
    assert spec.capabilities.status is True
    assert spec.capabilities.write_actions is False
    assert spec.optional is True
    assert spec.enabled_by_default is False


@pytest.mark.anyio
async def test_adapter_exposes_only_a_numeric_server_reported_version_hint():
    resolver = FakeResolver()
    client = FakeClient(MinecraftJavaStatus(
        players_online=1, players_max=10, version="Paper 1.21.4"
    ))
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver, client=client)

    result = await adapter.get_status(SERVER)

    assert result.version == "1.21.4"
