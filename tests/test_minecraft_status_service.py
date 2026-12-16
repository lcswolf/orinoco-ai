"""Offline tests for quick-first Minecraft Java status orchestration."""
from datetime import timezone

import pytest

from orinoco.game_servers.minecraft_adapter import MinecraftJavaAdapter
from orinoco.game_servers.minecraft_bedrock_adapter import MinecraftBedrockAdapter
from orinoco.game_servers.minecraft_bedrock import MinecraftBedrockStatus
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint
from orinoco.game_servers.rust_a2s import RustA2SStatus
from orinoco.game_servers.rust_adapter import RustA2SAdapter
from orinoco.game_servers.query import MinecraftJavaStatus
from orinoco.hosting.minecraft_status import MinecraftJavaStatusService, MinecraftStatusService


class FakeResolver:
    def __init__(self):
        self.servers = []

    async def __call__(self, server):
        self.servers.append(server)
        return ApprovedGameEndpoint(
            tenant_id=str(server.customer_id),
            resource_id=server.server_id,
            hostname="8.8.8.8",
            port=25565,
            approval_id="operator-approved-1",
        )


class FakeClient:
    def __init__(self):
        self.endpoints = []

    async def query(self, endpoint):
        self.endpoints.append(endpoint)
        return MinecraftJavaStatus(
            players_online=3,
            players_max=20,
            version="remote-text-is-not-forwarded",
        )


@pytest.mark.anyio
async def test_service_runs_only_level_one_and_returns_bounded_status():
    resolver = FakeResolver()
    client = FakeClient()
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver, client=client)
    service = MinecraftJavaStatusService(adapter=adapter, enabled=True)

    result = await service.check(authenticated_user_id=42, server_id="srvABC123")

    assert result.status == "healthy"
    assert result.details == {"players_online": 3, "players_max": 20}
    assert result.observed_at.tzinfo == timezone.utc
    assert resolver.servers[0].customer_id == 42
    assert resolver.servers[0].server_id == "srvABC123"
    assert client.endpoints[0].approval_id == "operator-approved-1"


@pytest.mark.anyio
async def test_service_routes_bedrock_status_through_raknet_adapter():
    class BedrockResolver:
        def __init__(self):
            self.servers = []

        async def __call__(self, server):
            self.servers.append(server)
            return ApprovedGameEndpoint(
                tenant_id=str(server.customer_id),
                resource_id=server.server_id,
                hostname="8.8.8.8",
                port=19132,
                approval_id="operator-approved-bedrock",
            )

    class BedrockClient:
        def __init__(self):
            self.endpoints = []

        async def query(self, endpoint):
            self.endpoints.append(endpoint)
            return MinecraftBedrockStatus(
                players_online=5,
                players_max=20,
                version="untrusted-bedrock-version",
            )

    resolver = BedrockResolver()
    client = BedrockClient()
    adapter = MinecraftBedrockAdapter(endpoint_resolver=resolver, client=client)
    service = MinecraftStatusService(
        adapters={"minecraft_bedrock": adapter},
        enabled=True,
    )

    result = await service.check(
        authenticated_user_id=42,
        server_id="srvBedrock1",
        game="minecraft_bedrock",
    )

    assert result.status == "healthy"
    assert result.details == {"players_online": 5, "players_max": 20}
    assert resolver.servers[0].game == "minecraft_bedrock"
    assert client.endpoints[0].port == 19132
    assert client.endpoints[0].approval_id == "operator-approved-bedrock"


@pytest.mark.anyio
async def test_service_rejects_invalid_authenticated_owner_before_resolver():
    resolver = FakeResolver()
    client = FakeClient()
    service = MinecraftJavaStatusService(
        adapter=MinecraftJavaAdapter(endpoint_resolver=resolver, client=client),
        enabled=True,
    )

    with pytest.raises(PermissionError, match="authenticated"):
        await service.check(authenticated_user_id=0, server_id="srvABC123")

    assert resolver.servers == []
    assert client.endpoints == []


@pytest.mark.anyio
async def test_service_rejects_invalid_server_reference_before_resolver():
    resolver = FakeResolver()
    client = FakeClient()
    service = MinecraftJavaStatusService(
        adapter=MinecraftJavaAdapter(endpoint_resolver=resolver, client=client),
        enabled=True,
    )

    with pytest.raises(ValueError, match="server reference"):
        await service.check(authenticated_user_id=42, server_id="")

    assert resolver.servers == []
    assert client.endpoints == []


@pytest.mark.anyio
async def test_service_rechecks_ownership_and_approval_for_each_quick_check():
    resolver = FakeResolver()
    client = FakeClient()
    service = MinecraftJavaStatusService(
        adapter=MinecraftJavaAdapter(endpoint_resolver=resolver, client=client),
        enabled=True,
    )

    first = await service.check(authenticated_user_id=42, server_id="srvABC123")
    second = await service.check(authenticated_user_id=42, server_id="srvABC123")

    assert first.status == second.status == "healthy"
    assert len(resolver.servers) == 2
    assert len(client.endpoints) == 2


@pytest.mark.anyio
async def test_service_is_disabled_by_default_without_operator_flag():
    resolver = FakeResolver()
    client = FakeClient()
    service = MinecraftJavaStatusService(
        adapter=MinecraftJavaAdapter(endpoint_resolver=resolver, client=client),
        enabled=False,
    )

    result = await service.check(authenticated_user_id=42, server_id="srvABC123")

    assert result.status == "unsupported"
    assert resolver.servers == []
    assert client.endpoints == []


@pytest.mark.anyio
async def test_service_assesses_workload_through_approved_status_adapter():
    resolver = FakeResolver()
    client = FakeClient()
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver, client=client)
    service = MinecraftJavaStatusService(adapter=adapter, enabled=True)
    egg = {
        "uuid": "12345678-1234-1234-1234-123456789abc",
        "name": "Minecraft Java",
    }

    assessment = await service.assess_workload(
        authenticated_user_id=42,
        server_id="srvABC123",
        egg=egg,
    )

    assert assessment.status == "identified"
    assert assessment.workload == "minecraft_java"
    assert assessment.software is None
    assert assessment.game_version is None
    assert assessment.software_version is None
    assert {fact.source for fact in assessment.evidence} == {
        "pterodactyl_egg",
        "live_status",
    }
    assert resolver.servers[0].customer_id == 42
    assert resolver.servers[0].server_id == "srvABC123"
    assert client.endpoints[0].approval_id == "operator-approved-1"


@pytest.mark.anyio
async def test_service_keeps_egg_unknown_when_status_checks_are_disabled():
    resolver = FakeResolver()
    client = FakeClient()
    service = MinecraftJavaStatusService(
        adapter=MinecraftJavaAdapter(endpoint_resolver=resolver, client=client),
        enabled=False,
    )

    assessment = await service.assess_workload(
        authenticated_user_id=42,
        server_id="srvABC123",
        egg={
            "uuid": "12345678-1234-1234-1234-123456789abc",
            "name": "Minecraft Java",
        },
    )

    assert assessment.status == "unknown"
    assert assessment.workload == "unknown"
    assert resolver.servers == []
    assert client.endpoints == []


@pytest.mark.anyio
async def test_service_rejects_invalid_owner_before_workload_assessment():
    resolver = FakeResolver()
    client = FakeClient()
    service = MinecraftJavaStatusService(
        adapter=MinecraftJavaAdapter(endpoint_resolver=resolver, client=client),
        enabled=True,
    )

    with pytest.raises(PermissionError, match="authenticated"):
        await service.assess_workload(
            authenticated_user_id=0,
            server_id="srvABC123",
            egg=None,
        )

    assert resolver.servers == []
    assert client.endpoints == []


@pytest.mark.anyio
async def test_assess_bedrock_workload_uses_approved_raknet_status():
    class BedrockResolver:
        def __init__(self): self.servers = []
        async def __call__(self, server):
            self.servers.append(server)
            return ApprovedGameEndpoint(
                tenant_id=str(server.customer_id), resource_id=server.server_id,
                hostname="8.8.8.8", port=19132, approval_id="bedrock-approved",
            )
    class BedrockClient:
        def __init__(self): self.endpoints = []
        async def query(self, endpoint):
            self.endpoints.append(endpoint)
            return MinecraftBedrockStatus(players_online=2, players_max=10, version="untrusted")
    resolver, client = BedrockResolver(), BedrockClient()
    service = MinecraftStatusService(
        adapters={"minecraft_bedrock": MinecraftBedrockAdapter(endpoint_resolver=resolver, client=client)},
        enabled=True,
    )
    result = await service.assess_workload(
        authenticated_user_id=42, server_id="bedrock-server",
        egg={"uuid": "12345678-1234-1234-1234-123456789abc", "name": "Minecraft Bedrock"},
        game="minecraft_bedrock",
    )
    assert result.status == "identified"
    assert result.workload == "minecraft_bedrock"
    assert result.game_version is None
    assert resolver.servers[0].game == "minecraft_bedrock"
    assert client.endpoints[0].port == 19132
    assert client.endpoints[0].approval_id == "bedrock-approved"


@pytest.mark.anyio
async def test_service_assesses_rust_only_with_approved_a2s_game_id_and_egg():
    class RustResolver:
        def __init__(self):
            self.servers = []
        async def __call__(self, server):
            self.servers.append(server)
            return ApprovedGameEndpoint(
                tenant_id=str(server.customer_id),
                resource_id=server.server_id,
                hostname="8.8.8.8",
                port=28015,
                approval_id="rust-approved",
                protocol="valve-a2s-info",
                transport="udp",
            )

    class RustClient:
        def __init__(self):
            self.endpoints = []
        async def query(self, endpoint):
            self.endpoints.append(endpoint)
            return RustA2SStatus(
                app_id=730, game_id=252490, players_online=4, players_max=100, bots=0
            )

    resolver, client = RustResolver(), RustClient()
    service = MinecraftStatusService(
        adapters={"rust": RustA2SAdapter(endpoint_resolver=resolver, client=client)},
        enabled=True,
    )
    assessment = await service.assess_workload(
        authenticated_user_id=42,
        server_id="srvRust123",
        egg={
            "uuid": "12345678-1234-1234-1234-123456789abc",
            "name": "Rust Dedicated",
        },
        game="rust",
    )
    assert assessment.status == "identified"
    assert assessment.workload == "rust"
    assert assessment.software is None
    assert assessment.game_version is None
    assert assessment.software_version is None
    assert {fact.source for fact in assessment.evidence} == {
        "pterodactyl_egg", "live_status"
    }
    assert resolver.servers[0].customer_id == 42
    assert resolver.servers[0].server_id == "srvRust123"
    assert resolver.servers[0].game == "rust"
    assert client.endpoints[0].protocol == "valve-a2s-info"
    assert client.endpoints[0].transport == "udp"


@pytest.mark.anyio
async def test_service_keeps_rust_egg_unknown_when_disabled():
    resolver = FakeResolver()
    client = FakeClient()
    service = MinecraftStatusService(
        adapters={"rust": RustA2SAdapter(endpoint_resolver=resolver, client=client)},
        enabled=False,
    )
    assessment = await service.assess_workload(
        authenticated_user_id=42,
        server_id="srvRust123",
        egg={
            "uuid": "12345678-1234-1234-1234-123456789abc",
            "name": "Rust Dedicated",
        },
        game="rust",
    )
    assert assessment.status == "unknown"
    assert assessment.workload == "unknown"
    assert resolver.servers == []
    assert client.endpoints == []
