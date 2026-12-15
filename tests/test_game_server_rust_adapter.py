from types import SimpleNamespace

import pytest

from orinoco.game_servers.contracts import ServerReference
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint
from orinoco.game_servers.rust_adapter import RustA2SAdapter


def _endpoint(**overrides):
    values = {
        "tenant_id": "42",
        "resource_id": "srvRust123",
        "hostname": "8.8.8.8",
        "port": 28015,
        "approval_id": "approved-rust",
        "protocol": "valve-a2s-info",
        "transport": "udp",
    }
    values.update(overrides)
    return ApprovedGameEndpoint(**values)


class FakeClient:
    def __init__(self, result):
        self.result = result
        self.endpoint = None

    async def query(self, endpoint):
        self.endpoint = endpoint
        return self.result


@pytest.mark.anyio
async def test_rust_adapter_requires_game_id_and_returns_only_numeric_details():
    endpoint = _endpoint()
    client = FakeClient(SimpleNamespace(
        app_id=730, game_id=252490, players_online=5, players_max=100, bots=0
    ))

    async def resolve(server):
        assert server == ServerReference(42, "srvRust123", "rust")
        return endpoint

    adapter = RustA2SAdapter(endpoint_resolver=resolve, client=client)
    status = await adapter.get_status(ServerReference(42, "srvRust123", "rust"))

    assert client.endpoint is endpoint
    assert status.adapter_id == "rust_a2s_status"
    assert status.server_id == "srvRust123"
    assert status.state == "online"
    assert status.players_online == 5
    assert status.players_max == 100
    assert status.details == {"game_id": 252490}
    assert status.version is None
    assert status.map_name is None


@pytest.mark.anyio
@pytest.mark.parametrize("game_id", [None, 0, 730, 252491, True])
async def test_rust_adapter_rejects_missing_or_non_rust_game_id(game_id):
    client = FakeClient(SimpleNamespace(
        app_id=730, game_id=game_id, players_online=0, players_max=100, bots=0
    ))

    async def resolve(_server):
        return _endpoint()

    adapter = RustA2SAdapter(endpoint_resolver=resolve, client=client)
    with pytest.raises(ValueError, match="did not identify as a Rust"):
        await adapter.get_status(ServerReference(42, "srvRust123", "rust"))


@pytest.mark.anyio
@pytest.mark.parametrize("changes", [
    {"tenant_id": "99"},
    {"resource_id": "another-server"},
    {"protocol": "minecraft-java-status"},
    {"transport": "tcp"},
])
async def test_rust_adapter_rejects_wrong_server_or_protocol_approval(changes):
    client = FakeClient(SimpleNamespace(
        app_id=730, game_id=252490, players_online=1, players_max=10, bots=0
    ))

    async def resolve(_server):
        return _endpoint(**changes)

    adapter = RustA2SAdapter(endpoint_resolver=resolve, client=client)
    with pytest.raises(PermissionError):
        await adapter.get_status(ServerReference(42, "srvRust123", "rust"))
    assert client.endpoint is None


@pytest.mark.anyio
async def test_rust_adapter_rejects_non_rust_server_reference():
    client = FakeClient(SimpleNamespace(
        app_id=730, game_id=252490, players_online=1, players_max=10, bots=0
    ))

    async def resolve(_server):
        return _endpoint()

    adapter = RustA2SAdapter(endpoint_resolver=resolve, client=client)
    with pytest.raises(ValueError, match="Rust only"):
        await adapter.get_status(ServerReference(42, "srvRust123", "minecraft_java"))
    assert client.endpoint is None
