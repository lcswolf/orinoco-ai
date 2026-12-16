"""Offline tests for fail-closed Pterodactyl Minecraft endpoint resolution."""
from datetime import datetime, timedelta, timezone

import pytest

from orinoco.game_servers.contracts import ServerReference
from orinoco.hosting.minecraft_resolver import (
    EndpointApproval,
    MINECRAFT_JAVA_PROTOCOL,
    MINECRAFT_JAVA_TRANSPORT,
    MINECRAFT_BEDROCK_PROTOCOL,
    MINECRAFT_BEDROCK_TRANSPORT,
    RUST_A2S_PROTOCOL,
    RUST_A2S_TRANSPORT,
    PterodactylMinecraftEndpointResolver,
)

SERVER = ServerReference(customer_id=42, server_id="srvABC123", game="minecraft_java")
BEDROCK_SERVER = ServerReference(customer_id=42, server_id="srvABC123", game="minecraft_bedrock")
RUST_SERVER = ServerReference(customer_id=42, server_id="srvABC123", game="rust")
CREDENTIAL = {"panel_origin": "https://panel.example.test", "encrypted_token": "encrypted-test-token"}
ALLOCATION = {"ip": "8.8.8.8", "port": 25565, "is_default": True, "operator_approval_required": True}


def make_approval(**overrides):
    values = {
        "approval_id": "operator-approval-1",
        "tenant_id": "42",
        "resource_id": "srvABC123",
        "protocol": MINECRAFT_JAVA_PROTOCOL,
        "transport": MINECRAFT_JAVA_TRANSPORT,
        "hostname": "8.8.8.8",
        "port": 25565,
        "approved": True,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
    }
    values.update(overrides)
    return EndpointApproval(**values)


class Harness:
    def __init__(self, *, approval=None, allocations=None, servers=None):
        self.credential = dict(CREDENTIAL)
        self.approval = approval
        self.allocations = [ALLOCATION] if allocations is None else allocations
        self.servers = [{"identifier": SERVER.server_id}] if servers is None else servers
        self.server_calls = []
        self.allocation_calls = []
        self.approval_calls = []

    def build(self):
        async def list_servers(origin, token):
            self.server_calls.append((origin, token))
            return self.servers

        async def list_allocations(origin, token, identifier):
            self.allocation_calls.append((origin, token, identifier))
            return self.allocations

        async def lookup(**kwargs):
            self.approval_calls.append(kwargs)
            if callable(self.approval):
                return self.approval(**kwargs)
            return self.approval

        return PterodactylMinecraftEndpointResolver(
            credential_loader=lambda _user_id: self.credential,
            token_decryptor=lambda encrypted: "decrypted-token" if encrypted == CREDENTIAL["encrypted_token"] else "",
            origin_provider=lambda: "https://panel.example.test",
            server_lister=list_servers,
            allocation_lister=list_allocations,
            approval_lookup=lookup,
        )


@pytest.mark.anyio
async def test_resolves_only_exact_fresh_server_allocation_and_approval():
    harness = Harness(approval=make_approval())
    resolver = harness.build()

    endpoint = await resolver(SERVER)

    assert endpoint.tenant_id == "42"
    assert endpoint.resource_id == "srvABC123"
    assert endpoint.hostname == "8.8.8.8"
    assert endpoint.port == 25565
    assert endpoint.approval_id == "operator-approval-1"
    assert endpoint.protocol == MINECRAFT_JAVA_PROTOCOL
    assert endpoint.transport == MINECRAFT_JAVA_TRANSPORT
    assert harness.server_calls == [("https://panel.example.test", "decrypted-token")]
    assert harness.allocation_calls == [
        ("https://panel.example.test", "decrypted-token", "srvABC123")
    ]
    assert harness.approval_calls == [{
        "tenant_id": "42",
        "resource_id": "srvABC123",
        "protocol": MINECRAFT_JAVA_PROTOCOL,
        "transport": MINECRAFT_JAVA_TRANSPORT,
        "hostname": "8.8.8.8",
        "port": 25565,
    }]


@pytest.mark.anyio
async def test_resolves_only_exact_approved_bedrock_udp_allocation():
    bedrock_allocation = {"ip": "8.8.8.8", "port": 19132}
    approval = make_approval(
        protocol=MINECRAFT_BEDROCK_PROTOCOL,
        transport=MINECRAFT_BEDROCK_TRANSPORT,
        port=19132,
    )
    harness = Harness(approval=approval, allocations=[bedrock_allocation])
    resolver = harness.build()

    endpoint = await resolver(BEDROCK_SERVER)

    assert endpoint.tenant_id == "42"
    assert endpoint.resource_id == "srvABC123"
    assert endpoint.hostname == "8.8.8.8"
    assert endpoint.port == 19132
    assert endpoint.approval_id == "operator-approval-1"
    assert endpoint.protocol == MINECRAFT_BEDROCK_PROTOCOL
    assert endpoint.transport == MINECRAFT_BEDROCK_TRANSPORT
    assert harness.approval_calls == [{
        "tenant_id": "42",
        "resource_id": "srvABC123",
        "protocol": MINECRAFT_BEDROCK_PROTOCOL,
        "transport": MINECRAFT_BEDROCK_TRANSPORT,
        "hostname": "8.8.8.8",
        "port": 19132,
    }]


@pytest.mark.anyio
async def test_resolves_rust_only_with_exact_valve_a2s_udp_approval():
    allocation = {"ip": "8.8.8.8", "port": 28015}
    approval = make_approval(
        protocol=RUST_A2S_PROTOCOL,
        transport=RUST_A2S_TRANSPORT,
        port=28015,
    )
    harness = Harness(approval=approval, allocations=[allocation])
    endpoint = await harness.build()(RUST_SERVER)

    assert endpoint.tenant_id == "42"
    assert endpoint.resource_id == "srvABC123"
    assert endpoint.hostname == "8.8.8.8"
    assert endpoint.port == 28015
    assert endpoint.approval_id == "operator-approval-1"
    assert endpoint.protocol == RUST_A2S_PROTOCOL
    assert endpoint.transport == RUST_A2S_TRANSPORT
    assert harness.approval_calls == [{
        "tenant_id": "42",
        "resource_id": "srvABC123",
        "protocol": RUST_A2S_PROTOCOL,
        "transport": RUST_A2S_TRANSPORT,
        "hostname": "8.8.8.8",
        "port": 28015,
    }]


@pytest.mark.anyio
async def test_rust_rejects_minecraft_and_bedrock_endpoint_approvals():
    for approval in (
        make_approval(),
        make_approval(
            protocol=MINECRAFT_BEDROCK_PROTOCOL,
            transport=MINECRAFT_BEDROCK_TRANSPORT,
            port=28015,
        ),
    ):
        harness = Harness(
            approval=approval,
            allocations=[{"ip": "8.8.8.8", "port": 28015}],
        )
        with pytest.raises(PermissionError):
            await harness.build()(RUST_SERVER)
        assert harness.approval_calls[0]["protocol"] == RUST_A2S_PROTOCOL
        assert harness.approval_calls[0]["transport"] == RUST_A2S_TRANSPORT


@pytest.mark.anyio
async def test_rust_approval_request_binds_valve_a2s_udp(monkeypatch, tmp_path):
    import orinoco.approvals.store as approval_store

    captured = {}

    def create_request(owner_id, intent, **kwargs):
        captured["owner_id"] = owner_id
        captured["intent"] = intent
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(approval_store, "create_approval_request", create_request)
    harness = Harness(allocations=[{"ip": "8.8.8.8", "port": 28015}])
    resolver = harness.build()

    await resolver.request_endpoint_approval(
        RUST_SERVER,
        hostname="8.8.8.8",
        port=28015,
        database_path=tmp_path / "approvals.sqlite3",
    )

    assert captured["owner_id"] == 42
    assert captured["intent"].payload == {
        "protocol": RUST_A2S_PROTOCOL,
        "transport": RUST_A2S_TRANSPORT,
        "hostname": "8.8.8.8",
        "port": 28015,
    }


@pytest.mark.anyio
async def test_bedrock_approval_request_binds_raknet_udp(monkeypatch, tmp_path):
    import orinoco.approvals.store as approval_store

    captured = {}

    def create_request(owner_id, intent, **kwargs):
        captured["owner_id"] = owner_id
        captured["intent"] = intent
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(approval_store, "create_approval_request", create_request)
    harness = Harness(allocations=[{"ip": "8.8.8.8", "port": 19132}])
    resolver = harness.build()

    await resolver.request_endpoint_approval(
        BEDROCK_SERVER,
        hostname="8.8.8.8",
        port=19132,
        database_path=tmp_path / "approvals.sqlite3",
    )

    assert captured["owner_id"] == 42
    assert captured["intent"].payload == {
        "protocol": MINECRAFT_BEDROCK_PROTOCOL,
        "transport": MINECRAFT_BEDROCK_TRANSPORT,
        "hostname": "8.8.8.8",
        "port": 19132,
    }


@pytest.mark.anyio
async def test_pterodactyl_visibility_alone_never_authorises_connection():
    harness = Harness(approval=None)
    resolver = harness.build()

    with pytest.raises(PermissionError, match="operator-approved"):
        await resolver(SERVER)


@pytest.mark.anyio
async def test_rejects_server_not_in_fresh_customer_inventory():
    harness = Harness(approval=make_approval(), servers=[])
    resolver = harness.build()

    with pytest.raises(PermissionError, match="not uniquely visible"):
        await resolver(SERVER)

    assert harness.allocation_calls == []
    assert harness.approval_calls == []


@pytest.mark.anyio
async def test_rejects_expired_or_mismatched_approval():
    for approval in (
        make_approval(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)),
        make_approval(tenant_id="43"),
        make_approval(resource_id="another-server"),
        make_approval(protocol="rust-a2s"),
        make_approval(transport="udp"),
        make_approval(hostname="1.1.1.1"),
        make_approval(port=25566),
        make_approval(approved=False),
    ):
        harness = Harness(approval=approval)
        with pytest.raises(PermissionError):
            await harness.build()(SERVER)


@pytest.mark.anyio
async def test_rejects_private_or_invalid_allocations_before_approval_lookup():
    harness = Harness(
        approval=make_approval(),
        allocations=[
            {"ip": "127.0.0.1", "port": 25565},
            {"ip": "10.0.0.2", "port": 25565},
            {"ip": "localhost", "port": 25565},
            {"ip": "8.8.8.8", "port": True},
        ],
    )
    with pytest.raises(PermissionError):
        await harness.build()(SERVER)

    assert harness.approval_calls == []


@pytest.mark.anyio
async def test_multiple_approved_allocations_fail_closed():
    harness = Harness(
        allocations=[
            ALLOCATION,
            {"ip": "1.1.1.1", "port": 25565},
        ],
        approval=lambda **kwargs: make_approval(
            hostname=kwargs["hostname"],
            port=kwargs["port"],
        ),
    )
    with pytest.raises(PermissionError, match="single"):
        await harness.build()(SERVER)


@pytest.mark.anyio
async def test_credential_replacement_during_lookup_revokes_resolution():
    calls = 0
    harness = Harness(approval=make_approval())

    def credential_loader(_user_id):
        nonlocal calls
        calls += 1
        if calls >= 3:
            return {"panel_origin": CREDENTIAL["panel_origin"], "encrypted_token": "new-token"}
        return harness.credential

    async def list_servers(_origin, _token):
        return harness.servers

    async def list_allocations(_origin, _token, _identifier):
        return harness.allocations

    async def approval_lookup(**_kwargs):
        return harness.approval

    resolver = PterodactylMinecraftEndpointResolver(
        credential_loader=credential_loader,
        token_decryptor=lambda _value: "decrypted-token",
        origin_provider=lambda: "https://panel.example.test",
        server_lister=list_servers,
        allocation_lister=list_allocations,
        approval_lookup=approval_lookup,
    )

    with pytest.raises(PermissionError, match="changed"):
        await resolver(SERVER)


@pytest.mark.anyio
async def test_rejects_unsupported_game():
    resolver = Harness(approval=make_approval()).build()
    with pytest.raises(PermissionError, match="supported game server"):
        await resolver(ServerReference(customer_id=42, server_id="srvABC123", game="unknown_game"))
