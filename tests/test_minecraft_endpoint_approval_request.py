"""Offline tests for creating pending operator endpoint-approval requests."""
import pytest

from orinoco.approvals.store import ApprovalStatus, get_approval_request
from orinoco.db import create_user, initialise_database
from orinoco.game_servers.contracts import ServerReference
from orinoco.hosting.minecraft_resolver import (
    EndpointApproval,
    PterodactylMinecraftEndpointResolver,
)

ALLOCATION = {"ip": "8.8.8.8", "port": 25565, "is_default": True}


@pytest.fixture
def approval_request_environment(tmp_path):
    database = tmp_path / "endpoint-request.sqlite3"
    initialise_database(database)
    owner = create_user("endpointrequest", "a-long-test-password-123", database_path=database)
    credential = {
        "panel_origin": "https://panel.example.test",
        "encrypted_token": "encrypted-token",
    }
    calls = {"servers": 0, "allocations": 0, "game": 0}

    async def list_servers(origin, token):
        calls["servers"] += 1
        assert origin == credential["panel_origin"]
        assert token == "decrypted-token"
        return [{"identifier": "srvABC123"}]

    async def list_allocations(origin, token, identifier):
        calls["allocations"] += 1
        assert identifier == "srvABC123"
        return [ALLOCATION]

    resolver = PterodactylMinecraftEndpointResolver(
        credential_loader=lambda user_id: credential if user_id == owner.id else None,
        token_decryptor=lambda encrypted: "decrypted-token" if encrypted == "encrypted-token" else "",
        origin_provider=lambda: "https://panel.example.test",
        server_lister=list_servers,
        allocation_lister=list_allocations,
        approval_lookup=lambda **_kwargs: None,
    )
    return database, owner, resolver, calls


@pytest.mark.anyio
async def test_request_creates_exact_pending_operator_approval_without_game_traffic(
    approval_request_environment,
):
    database, owner, resolver, calls = approval_request_environment

    request = await resolver.request_endpoint_approval(
        ServerReference(owner.id, "srvABC123", "minecraft_java"),
        hostname="8.8.8.8",
        port=25565,
        database_path=database,
        expires_in_seconds=3600,
    )

    assert request.status is ApprovalStatus.PENDING
    assert request.owner_user_id == owner.id
    assert request.intent["operation"] == "game_server.endpoint.approve"
    assert request.intent["provider_id"] == "pterodactyl"
    assert request.intent["resource_id"] == "srvABC123"
    assert request.intent["payload"] == {
        "protocol": "minecraft-java-status",
        "transport": "tcp",
        "hostname": "8.8.8.8",
        "port": 25565,
    }
    assert calls == {"servers": 1, "allocations": 1, "game": 0}
    assert get_approval_request(request.approval_id, owner.id, database_path=database) == request


@pytest.mark.anyio
async def test_request_rejects_destination_not_in_current_allocation_list(
    approval_request_environment,
):
    database, owner, resolver, calls = approval_request_environment

    with pytest.raises(PermissionError, match="not an allocation"):
        await resolver.request_endpoint_approval(
            ServerReference(owner.id, "srvABC123", "minecraft_java"),
            hostname="1.1.1.1",
            port=25565,
            database_path=database,
        )

    assert calls["servers"] == 1
    assert calls["allocations"] == 1


@pytest.mark.anyio
async def test_request_rejects_private_or_noncanonical_ip_before_panel_call(
    approval_request_environment,
):
    database, owner, resolver, calls = approval_request_environment

    for hostname in ("127.0.0.1", "10.0.0.2", "localhost", "008.008.008.008"):
        with pytest.raises((PermissionError, ValueError)):
            await resolver.request_endpoint_approval(
                ServerReference(owner.id, "srvABC123", "minecraft_java"),
                hostname=hostname,
                port=25565,
                database_path=database,
            )

    assert calls == {"servers": 0, "allocations": 0, "game": 0}


@pytest.mark.anyio
async def test_request_rejects_server_not_visible_to_customer(
    approval_request_environment,
):
    database, owner, resolver, _calls = approval_request_environment
    original_lister = resolver._server_lister

    async def hidden_servers(_origin, _token):
        return []

    resolver._server_lister = hidden_servers
    with pytest.raises(PermissionError, match="not uniquely visible"):
        await resolver.request_endpoint_approval(
            ServerReference(owner.id, "srvABC123", "minecraft_java"),
            hostname="8.8.8.8",
            port=25565,
            database_path=database,
        )
    resolver._server_lister = original_lister
