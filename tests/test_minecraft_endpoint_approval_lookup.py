"""Integration tests for durable operator approval lookup."""
from datetime import datetime, timezone

import pytest

from orinoco.approvals.policy import OperationClass, OperationIntent
from orinoco.approvals.store import (
    ApprovalStatus,
    create_approval_request,
    decide_approval_request,
    revoke_approval_request,
)
from orinoco.db import create_user, initialise_database
from orinoco.hosting.minecraft_resolver import build_operator_approval_lookup


def make_intent(owner_id: int, *, hostname="8.8.8.8", port=25565):
    return OperationIntent(
        requester_id=str(owner_id),
        tenant_id=str(owner_id),
        provider_id="pterodactyl",
        resource_id="srvABC123",
        operation="game_server.endpoint.approve",
        operation_class=OperationClass.REVERSIBLE,
        required_capability="game_server_status",
        payload={
            "protocol": "minecraft-java-status",
            "transport": "tcp",
            "hostname": hostname,
            "port": port,
        },
        policy_version="game-server-endpoint-v1",
    )


@pytest.fixture
def approval_database(tmp_path):
    path = tmp_path / "endpoint-approvals.sqlite3"
    initialise_database(path)
    owner = create_user("endpointowner", "a-long-test-password-123", database_path=path)
    admin = create_user(
        "endpointadmin", "a-long-test-password-123", role="admin", database_path=path
    )
    return path, owner, admin


@pytest.mark.anyio
async def test_operator_approved_exact_endpoint_is_available_until_expiry_or_revocation(
    approval_database,
):
    path, owner, admin = approval_database
    intent = make_intent(owner.id)
    request = create_approval_request(
        owner.id, intent, expires_in_seconds=3600, database_path=path
    )
    assert request.status is ApprovalStatus.PENDING
    approved = decide_approval_request(
        request.approval_id,
        owner.id,
        approve=True,
        actor_user_id=admin.id,
        database_path=path,
    )
    assert approved.decided_by_user_id == admin.id

    lookup = build_operator_approval_lookup(database_path=path)
    record = await lookup(
        tenant_id=str(owner.id),
        resource_id="srvABC123",
        protocol="minecraft-java-status",
        transport="tcp",
        hostname="8.8.8.8",
        port=25565,
    )

    assert record is not None
    assert record.approval_id == request.approval_id
    assert record.tenant_id == str(owner.id)
    assert record.resource_id == "srvABC123"
    assert record.hostname == "8.8.8.8"
    assert record.port == 25565
    assert record.approved is True
    assert record.expires_at.tzinfo is not None
    assert record.expires_at > datetime.now(timezone.utc)

    assert revoke_approval_request(
        request.approval_id,
        owner.id,
        actor_user_id=admin.id,
        database_path=path,
    )
    assert await lookup(
        tenant_id=str(owner.id),
        resource_id="srvABC123",
        protocol="minecraft-java-status",
        transport="tcp",
        hostname="8.8.8.8",
        port=25565,
    ) is None


@pytest.mark.anyio
async def test_pending_or_different_endpoint_approval_is_not_authority(approval_database):
    path, owner, _admin = approval_database
    request = create_approval_request(
        owner.id, make_intent(owner.id), expires_in_seconds=3600, database_path=path
    )
    lookup = build_operator_approval_lookup(database_path=path)

    assert await lookup(
        tenant_id=str(owner.id),
        resource_id="srvABC123",
        protocol="minecraft-java-status",
        transport="tcp",
        hostname="8.8.8.8",
        port=25565,
    ) is None
    assert await lookup(
        tenant_id=str(owner.id),
        resource_id="srvABC123",
        protocol="minecraft-java-status",
        transport="tcp",
        hostname="1.1.1.1",
        port=25565,
    ) is None
    assert request.status is ApprovalStatus.PENDING


@pytest.mark.anyio
async def test_lookup_is_owner_scoped(approval_database):
    path, owner, admin = approval_database
    intent = make_intent(owner.id)
    request = create_approval_request(
        owner.id, intent, expires_in_seconds=3600, database_path=path
    )
    decide_approval_request(
        request.approval_id,
        owner.id,
        approve=True,
        actor_user_id=admin.id,
        database_path=path,
    )
    lookup = build_operator_approval_lookup(database_path=path)

    assert await lookup(
        tenant_id=str(owner.id + 1000),
        resource_id="srvABC123",
        protocol="minecraft-java-status",
        transport="tcp",
        hostname="8.8.8.8",
        port=25565,
    ) is None
