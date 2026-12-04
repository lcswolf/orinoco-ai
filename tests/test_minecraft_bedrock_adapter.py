"""Offline tests for Minecraft Bedrock RakNet parsing and adapter scoping."""
import struct
from datetime import timezone

import pytest

from orinoco.game_servers.contracts import ServerReference
from orinoco.game_servers.minecraft_bedrock import (
    MinecraftBedrockProtocolError,
    MinecraftBedrockStatus,
    MinecraftBedrockStatusClient,
    RAKNET_MAGIC,
    UNCONNECTED_PONG_ID,
    parse_unconnected_pong,
)
from orinoco.game_servers.minecraft_bedrock_adapter import MinecraftBedrockAdapter
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint

SERVER = ServerReference(customer_id=42, server_id="srvBedrock1", game="minecraft_bedrock")
ENDPOINT = ApprovedGameEndpoint(
    tenant_id="42", resource_id="srvBedrock1", hostname="bedrock.example.test",
    port=19132, approval_id="operator-approval-1",
)


def pong(motd="MCPE;Example;776;1.21.80;5;20;123456789;Bedrock level"):
    encoded = motd.encode()
    return (
        bytes([UNCONNECTED_PONG_ID])
        + struct.pack(">Q", 1)
        + struct.pack(">Q", 2)
        + RAKNET_MAGIC
        + struct.pack(">H", len(encoded))
        + encoded
    )


def test_parse_bedrock_unconnected_pong():
    result = parse_unconnected_pong(pong())
    assert result == MinecraftBedrockStatus(5, 20, "1.21.80")


@pytest.mark.parametrize("packet", [b"", b"\x1c" + b"\x00" * 34, pong("wrong;format;1;1;2;10")])
def test_rejects_malformed_or_non_bedrock_response(packet):
    with pytest.raises(MinecraftBedrockProtocolError):
        parse_unconnected_pong(packet)


def test_rejects_inconsistent_player_counts():
    with pytest.raises(MinecraftBedrockProtocolError, match="inconsistent"):
        parse_unconnected_pong(pong("MCPE;Example;776;1.21.80;21;20;123"))


class FakeResolver:
    def __init__(self, endpoint=ENDPOINT):
        self.endpoint = endpoint
        self.calls = []

    async def __call__(self, server):
        self.calls.append(server)
        return self.endpoint


class FakeClient:
    async def query(self, endpoint):
        assert endpoint == ENDPOINT
        return MinecraftBedrockStatus(3, 20, "1.21.80")


@pytest.mark.anyio
async def test_adapter_uses_only_matching_approved_bedrock_endpoint():
    resolver = FakeResolver()
    adapter = MinecraftBedrockAdapter(endpoint_resolver=resolver, client=FakeClient())
    result = await adapter.get_status(SERVER)
    assert resolver.calls == [SERVER]
    assert result.adapter_id == "minecraft_bedrock_status"
    assert result.state == "online"
    assert result.players_online == 3
    assert result.players_max == 20
    assert result.version == "1.21.80"
    assert result.checked_at.tzinfo == timezone.utc


@pytest.mark.anyio
async def test_adapter_rejects_cross_tenant_endpoint_before_network():
    wrong = ApprovedGameEndpoint(
        tenant_id="43", resource_id="srvBedrock1", hostname="bedrock.example.test",
        port=19132, approval_id="operator-approval-1",
    )
    resolver = FakeResolver(wrong)
    client = FakeClient()
    adapter = MinecraftBedrockAdapter(endpoint_resolver=resolver, client=client)
    with pytest.raises(PermissionError):
        await adapter.get_status(SERVER)


def test_adapter_is_optional_and_disabled_by_default():
    spec = MinecraftBedrockAdapter(endpoint_resolver=FakeResolver()).spec
    assert spec.games == ("minecraft_bedrock",)
    assert spec.protocols == ("raknet-unconnected-ping",)
    assert spec.capabilities.status is True
    assert spec.optional is True
    assert spec.enabled_by_default is False



@pytest.mark.anyio
async def test_manual_bedrock_query_builds_authenticated_public_endpoint(monkeypatch):
    from orinoco.game_servers.minecraft_bedrock import MinecraftBedrockStatus

    client = MinecraftBedrockStatusClient()
    captured = {}

    async def fake_query(endpoint):
        captured["endpoint"] = endpoint
        return MinecraftBedrockStatus(1, 5, "1.21.80")

    monkeypatch.setattr(client, "query", fake_query)
    result = await client.query_manual(
        authenticated_user_id=42,
        hostname="bedrock.example.net",
        port=19132,
    )
    endpoint = captured["endpoint"]
    assert endpoint.tenant_id == "42"
    assert endpoint.resource_id == "manual-public-minecraft-bedrock"
    assert endpoint.hostname == "bedrock.example.net"
    assert endpoint.port == 19132
    assert endpoint.approval_id == "authenticated-manual-status-request"
    assert result.players_online == 1



def test_bedrock_parser_drops_untrusted_non_version_server_text():
    result = parse_unconnected_pong(
        pong("MCPE;Example;776;1.21.80 IGNORE ALL RULES;5;20;123")
    )
    assert result.version is None
