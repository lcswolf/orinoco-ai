"""Tests for the game-server update approval-intent boundary."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from orinoco.approvals.policy import (
    AuthorizationContext,
    OperationClass,
    ProviderCapabilities,
)
from orinoco.approvals.store import (
    ApprovalStatus,
    get_approval_request,
)
from orinoco.db import create_user, initialise_database
from orinoco.game_servers.evidence import ServerEvidence, assess_workload
from orinoco.game_servers.update_approval import (
    UpdateApprovalError,
    create_update_approval_request,
)
from orinoco.game_servers.update_preflight import UpdatePreflightEvidence
from orinoco.game_servers.update_strategy import UpdateStrategy

NOW = datetime(2026, 12, 18, tzinfo=UTC)
EGG = "12345678-1234-1234-1234-123456789abc"


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "update-approvals.sqlite3"
    initialise_database(path)
    owner = create_user(
        "updatecustomer",
        "a-long-test-password-123",
        database_path=path,
    )
    return path, owner


def _assessment():
    return assess_workload((
        ServerEvidence("egg_name", "Minecraft Java Paper", "pterodactyl_egg", NOW),
        ServerEvidence("egg_uuid", EGG, "pterodactyl_egg", NOW),
        ServerEvidence("live_protocol", "Minecraft Java", "live_status", NOW),
        ServerEvidence("software", "Paper", "trusted_metadata", NOW),
        ServerEvidence("game_version", "1.21.4", "trusted_metadata", NOW),
    ))


def _strategy():
    return UpdateStrategy(
        strategy_id="paper_egg_reinstall",
        workload="minecraft_java",
        software="Paper",
        installation_method="pterodactyl_egg",
        kind="egg_reinstall",
        source_url="https://docs.papermc.io/paper/",
        egg_uuid=EGG,
        enabled=True,
        reviewed=True,
        preservation_verified=True,
        backup_verified=True,
        rollback_verified=True,
    )


def _evidence(**changes):
    values = {
        "target_version": "1.21.5",
        "target_source_kind": "official_release_api",
        "target_source_url": "https://papermc.io/",
        "target_fetched_at": NOW,
        "target_expires_at": NOW + timedelta(hours=12),
        "compatibility": "compatible",
        "compatibility_source_url": "https://docs.papermc.io/",
        "compatibility_checked_at": NOW,
        "preconditions_checked_at": NOW,
        "permissions_verified": True,
        "required_disk_bytes": 2_000_000,
        "available_disk_bytes": 4_000_000,
        "backup_capable": True,
        "preservation_scope": ("worlds", "configs", "plugins"),
        "preservation_verified": True,
        "rollback_available": True,
        "rollback_method": "Restore the verified pre-update backup.",
        "expected_downtime_seconds": 300,
    }
    values.update(changes)
    return UpdatePreflightEvidence(**values)


def _authorization(owner_id):
    return AuthorizationContext(
        requester_id=str(owner_id),
        tenant_id=f"tenant-{owner_id}",
        resource_tenant_id=f"tenant-{owner_id}",
        provider_id="pterodactyl",
        resource_id="server-identifier",
        operation="game_server.update",
        operation_class=OperationClass.HIGH_IMPACT,
        required_capability="game_server.update",
        authenticated=True,
        provider_healthy=True,
        provider_permission=True,
        administrator_policy_allowed=True,
        customer_consent_active=True,
        consent_required=True,
        matching_approval_digest=None,
    )


def _capabilities():
    return ProviderCapabilities(
        provider_id="pterodactyl",
        resource_id="server-identifier",
        supported=frozenset({"game_server.update"}),
    )


def _create(path, owner, **changes):
    values = {
        "owner_user_id": owner.id,
        "assessment": _assessment(),
        "installation_method": "pterodactyl_egg",
        "strategies": (_strategy(),),
        "evidence": _evidence(),
        "authorization": _authorization(owner.id),
        "capabilities": _capabilities(),
        "policy_version": "hosting-update-policy-v3",
        "egg_uuid": EGG,
        "now": NOW,
        "database_path": path,
    }
    values.update(changes)
    return create_update_approval_request(**values)


def test_creates_customer_owned_exact_high_impact_approval(database):
    path, owner = database
    request = _create(path, owner)

    assert request.status is ApprovalStatus.PENDING
    assert request.owner_user_id == owner.id
    assert request.intent["operation"] == "game_server.update"
    assert request.intent["operation_class"] == "high_impact"
    assert request.intent["required_capability"] == "game_server.update"
    assert request.intent["policy_version"] == "hosting-update-policy-v3"
    payload = request.intent["payload"]
    assert payload["target_version"] == "1.21.5"
    assert payload["strategy_id"] == "paper_egg_reinstall"
    assert payload["preservation_scope"] == ["worlds", "configs", "plugins"]
    assert payload["backup_required"] is True
    assert payload["backup_must_be_created_and_verified_before_execution"] is True
    assert payload["rollback_method"] == "Restore the verified pre-update backup."
    assert get_approval_request(request.approval_id, owner.id, database_path=path) == request


@pytest.mark.parametrize(
    "authorization",
    [
        lambda value: replace(value, authenticated=False),
        lambda value: replace(value, provider_healthy=False),
        lambda value: replace(value, provider_permission=False),
        lambda value: replace(value, administrator_policy_allowed=False),
        lambda value: replace(value, customer_consent_active=False),
        lambda value: replace(value, resource_tenant_id="another-tenant"),
        lambda value: replace(value, operation="game_server.restart"),
        lambda value: replace(value, required_capability="game_server.restart"),
    ],
)
def test_any_failed_authorization_gate_prevents_request(database, authorization):
    path, owner = database
    with pytest.raises(UpdateApprovalError):
        _create(path, owner, authorization=authorization(_authorization(owner.id)))


def test_customer_consent_cannot_be_marked_optional(database):
    path, owner = database
    with pytest.raises(UpdateApprovalError, match="Active customer consent"):
        _create(
            path,
            owner,
            authorization=replace(_authorization(owner.id), consent_required=False),
        )


def test_existing_approval_digest_cannot_be_reused(database):
    path, owner = database
    with pytest.raises(UpdateApprovalError, match="reuse an existing approval"):
        _create(
            path,
            owner,
            authorization=replace(
                _authorization(owner.id),
                matching_approval_digest="a" * 64,
            ),
        )


@pytest.mark.parametrize(
    ("evidence", "message"),
    [
        (_evidence(compatibility="unknown"), "preflight is not ready"),
        (_evidence(compatibility="incompatible"), "preflight is not ready"),
        (_evidence(backup_capable=False), "preflight is not ready"),
        (_evidence(available_disk_bytes=1), "preflight is not ready"),
        (
            _evidence(
                target_fetched_at=NOW - timedelta(days=2),
                target_expires_at=NOW - timedelta(days=1),
            ),
            "preflight is not ready",
        ),
    ],
)
def test_blocked_or_stale_preflight_never_creates_request(database, evidence, message):
    path, owner = database
    with pytest.raises(UpdateApprovalError, match=message):
        _create(path, owner, evidence=evidence)


def test_unknown_or_ambiguous_strategy_never_creates_request(database):
    path, owner = database
    with pytest.raises(UpdateApprovalError, match="strategy could not be verified"):
        _create(path, owner, strategies=())


def test_unverified_installation_identity_never_creates_request(database):
    path, owner = database
    with pytest.raises(UpdateApprovalError, match="strategy could not be verified"):
        _create(path, owner, egg_uuid="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


def test_missing_provider_capability_never_creates_request(database):
    path, owner = database
    unsupported = ProviderCapabilities(
        provider_id="pterodactyl",
        resource_id="server-identifier",
        supported=frozenset({"server.restart"}),
    )
    with pytest.raises(UpdateApprovalError, match="authorization checks did not pass"):
        _create(path, owner, capabilities=unsupported)


def test_requester_must_match_authenticated_customer(database):
    path, owner = database
    wrong_owner_context = replace(
        _authorization(owner.id),
        requester_id=str(owner.id + 1),
    )
    with pytest.raises(UpdateApprovalError, match="requester does not match"):
        _create(path, owner, authorization=wrong_owner_context)


@pytest.mark.parametrize("owner_id", [0, -1, True, "1"])
def test_invalid_customer_identity_is_rejected(database, owner_id):
    path, owner = database
    with pytest.raises(UpdateApprovalError, match="authenticated customer"):
        _create(path, owner, owner_user_id=owner_id)


@pytest.mark.parametrize("policy_version", ["", "  ", chr(1), "x" * 129])
def test_invalid_administrator_policy_version_is_rejected(database, policy_version):
    path, owner = database
    with pytest.raises(UpdateApprovalError, match="policy version is invalid"):
        _create(path, owner, policy_version=policy_version)
