"""Tests for durable, owner-scoped approval lifecycle primitives."""

from datetime import UTC, datetime, timedelta

import pytest

from orinoco.approvals import store
from orinoco.approvals.policy import OperationClass, OperationIntent
from orinoco.approvals.store import (
    ApprovalError,
    ApprovalStatus,
    consume_approval_request,
    create_approval_request,
    decide_approval_request,
    get_approval_request,
    find_approved_requests,
    invalidate_approval_requests,
    list_approval_events,
    list_pending_game_server_update_approvals,
    revoke_approval_request,
)
from orinoco.db import change_user_password, create_user, initialise_database


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "approvals.sqlite3"
    initialise_database(path)
    owner = create_user("approvalowner", "a-long-test-password-123", database_path=path)
    other = create_user("approvalother", "a-long-test-password-123", database_path=path)
    admin = create_user("approvaladmin", "a-long-test-password-123", role="admin", database_path=path)
    return path, owner, other, admin


@pytest.fixture
def clock(monkeypatch):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(store, "_utc_now", lambda: now)
    return lambda seconds=0: now + timedelta(seconds=seconds)


def make_intent(owner_id, *, operation_class=OperationClass.REVERSIBLE, payload=None, operation="file.write"):
    return OperationIntent(
        requester_id=str(owner_id),
        tenant_id=f"tenant-{owner_id}",
        provider_id="ptero",
        resource_id="server-42",
        operation=operation,
        operation_class=operation_class,
        required_capability="file_write",
        payload={"path": "server.properties", "motd": "hello"} if payload is None else payload,
        policy_version="policy-v1",
    )


def test_request_is_owner_scoped_and_stores_exact_intent(database, clock):
    path, owner, other, admin = database
    intent = make_intent(owner.id)
    request = create_approval_request(owner.id, intent, database_path=path)

    assert request.status is ApprovalStatus.PENDING
    assert request.intent_digest == intent.canonical_digest()
    assert request.intent["payload"] == intent.canonical_payload()
    assert request.expires_at > request.created_at
    assert get_approval_request(request.approval_id, other.id, database_path=path) is None
    assert [event.event_type for event in list_approval_events(
        request.approval_id, owner.id, database_path=path
    )] == ["requested"]


def test_intent_requester_must_match_authenticated_owner(database):
    path, owner, other, _admin = database
    with pytest.raises(ApprovalError, match="requester must match"):
        create_approval_request(owner.id, make_intent(other.id), database_path=path)


def test_read_only_intent_cannot_create_approval(database):
    path, owner, _, _admin = database
    with pytest.raises(ApprovalError, match="Read-only"):
        create_approval_request(
            owner.id, make_intent(owner.id, operation_class=OperationClass.READ_ONLY),
            database_path=path,
        )


@pytest.mark.parametrize("ttl", [0, 29, 86401, True, 30.5, "300"])
def test_invalid_expiry_is_rejected(database, ttl):
    path, owner, _, _admin = database
    with pytest.raises(ApprovalError, match="expiry"):
        create_approval_request(owner.id, make_intent(owner.id), expires_in_seconds=ttl, database_path=path)


def test_approval_is_exact_single_use_and_audited(database, clock):
    path, owner, _, _admin = database
    intent = make_intent(owner.id)
    request = create_approval_request(owner.id, intent, database_path=path)
    approved = decide_approval_request(request.approval_id, owner.id, approve=True, database_path=path)
    assert approved.status is ApprovalStatus.APPROVED
    assert not consume_approval_request(
        request.approval_id, owner.id, "0" * 64, database_path=path
    )
    assert consume_approval_request(
        request.approval_id, owner.id, intent.canonical_digest(), database_path=path
    )
    assert not consume_approval_request(
        request.approval_id, owner.id, intent.canonical_digest(), database_path=path
    )
    consumed = get_approval_request(request.approval_id, owner.id, database_path=path)
    assert consumed.status is ApprovalStatus.CONSUMED
    assert [event.event_type for event in list_approval_events(
        request.approval_id, owner.id, database_path=path
    )] == ["requested", "approved", "consumed"]


def test_rejected_request_cannot_be_approved_or_consumed(database):
    path, owner, _, _admin = database
    request = create_approval_request(owner.id, make_intent(owner.id), database_path=path)
    rejected = decide_approval_request(request.approval_id, owner.id, approve=False, database_path=path)
    assert rejected.status is ApprovalStatus.REJECTED
    with pytest.raises(ApprovalError, match="no longer pending"):
        decide_approval_request(request.approval_id, owner.id, approve=True, database_path=path)
    assert not consume_approval_request(
        request.approval_id, owner.id, request.intent_digest, database_path=path
    )


def test_approved_request_expires_before_consumption(database, clock, monkeypatch):
    path, owner, _, _admin = database
    request = create_approval_request(
        owner.id, make_intent(owner.id), expires_in_seconds=30, database_path=path
    )
    decide_approval_request(request.approval_id, owner.id, approve=True, database_path=path)
    monkeypatch.setattr(store, "_utc_now", lambda: clock(31))
    expired = get_approval_request(request.approval_id, owner.id, database_path=path)
    assert expired.status is ApprovalStatus.EXPIRED
    assert not consume_approval_request(
        request.approval_id, owner.id, request.intent_digest, database_path=path
    )
    assert [event.event_type for event in list_approval_events(
        request.approval_id, owner.id, database_path=path
    )] == ["requested", "approved", "expired"]


def test_pending_request_expires_and_cannot_be_approved(database, clock, monkeypatch):
    path, owner, _, _admin = database
    request = create_approval_request(
        owner.id, make_intent(owner.id), expires_in_seconds=30, database_path=path
    )
    monkeypatch.setattr(store, "_utc_now", lambda: clock(31))
    with pytest.raises(ApprovalError, match="expired"):
        decide_approval_request(request.approval_id, owner.id, approve=True, database_path=path)
    assert [event.event_type for event in list_approval_events(
        request.approval_id, owner.id, database_path=path
    )] == ["requested", "expired"]
    assert get_approval_request(request.approval_id, owner.id, database_path=path).status is ApprovalStatus.EXPIRED


def test_update_approval_listing_skips_expired_rows_beyond_expiry_batch(database, clock, monkeypatch):
    path, owner, _other, _admin = database
    expired = [
        create_approval_request(
            owner.id,
            make_intent(owner.id, operation="game_server.update"),
            expires_in_seconds=30,
            database_path=path,
        )
        for _ in range(3)
    ]

    monkeypatch.setattr(store, "_utc_now", lambda: clock(31))
    fresh = create_approval_request(
        owner.id,
        make_intent(owner.id, operation="game_server.update"),
        expires_in_seconds=30,
        database_path=path,
    )

    listed = list_pending_game_server_update_approvals(
        owner.id, limit=1, database_path=path
    )

    assert [item.approval_id for item in listed] == [fresh.approval_id]
    assert get_approval_request(expired[0].approval_id, owner.id, database_path=path).status is ApprovalStatus.EXPIRED


def test_revocation_prevents_consumption_and_is_idempotently_denied_after(database):
    path, owner, _, _admin = database
    request = create_approval_request(owner.id, make_intent(owner.id), database_path=path)
    decide_approval_request(request.approval_id, owner.id, approve=True, database_path=path)
    assert revoke_approval_request(request.approval_id, owner.id, database_path=path)
    assert not revoke_approval_request(request.approval_id, owner.id, database_path=path)
    assert not consume_approval_request(
        request.approval_id, owner.id, request.intent_digest, database_path=path
    )
    assert get_approval_request(request.approval_id, owner.id, database_path=path).status is ApprovalStatus.REVOKED


def test_only_owner_can_decide_or_revoke(database):
    path, owner, other, _admin = database
    request = create_approval_request(owner.id, make_intent(owner.id), database_path=path)
    with pytest.raises(ApprovalError, match="not found"):
        decide_approval_request(request.approval_id, other.id, approve=True, database_path=path)
    assert not revoke_approval_request(request.approval_id, other.id, database_path=path)



def test_concurrent_consumers_can_use_approval_only_once(database):
    from concurrent.futures import ThreadPoolExecutor

    path, owner, _, _admin = database
    intent = make_intent(owner.id)
    request = create_approval_request(owner.id, intent, database_path=path)
    decide_approval_request(request.approval_id, owner.id, approve=True, database_path=path)

    def consume():
        return consume_approval_request(
            request.approval_id, owner.id, intent.canonical_digest(), database_path=path
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: consume(), range(6)))
    assert sum(results) == 1


def test_decision_requires_an_explicit_boolean(database):
    path, owner, _, _admin = database
    request = create_approval_request(owner.id, make_intent(owner.id), database_path=path)
    with pytest.raises(ApprovalError, match="explicit"):
        decide_approval_request(request.approval_id, owner.id, approve=1, database_path=path)


def test_trust_change_invalidates_all_pending_and_approved_requests(database):
    path, owner, _, _admin = database
    approved_request = create_approval_request(owner.id, make_intent(owner.id), database_path=path)
    pending_request = create_approval_request(
        owner.id, make_intent(owner.id, payload={"path": "another.ini"}), database_path=path
    )
    consumed_request = create_approval_request(
        owner.id, make_intent(owner.id, payload={"path": "once.ini"}), database_path=path
    )
    decide_approval_request(approved_request.approval_id, owner.id, approve=True, database_path=path)
    decide_approval_request(consumed_request.approval_id, owner.id, approve=True, database_path=path)
    assert consume_approval_request(
        consumed_request.approval_id, owner.id, consumed_request.intent_digest, database_path=path
    )

    assert invalidate_approval_requests(owner.id, "credential_revoked", database_path=path) == 2
    assert get_approval_request(approved_request.approval_id, owner.id, database_path=path).status is ApprovalStatus.INVALIDATED
    assert get_approval_request(pending_request.approval_id, owner.id, database_path=path).status is ApprovalStatus.INVALIDATED
    assert get_approval_request(consumed_request.approval_id, owner.id, database_path=path).status is ApprovalStatus.CONSUMED
    events = list_approval_events(approved_request.approval_id, owner.id, database_path=path)
    assert events[-1].event_type == "invalidated"
    assert events[-1].reason == "credential_revoked"
    assert not consume_approval_request(
        approved_request.approval_id, owner.id, approved_request.intent_digest, database_path=path
    )


def test_invalidation_rejects_unknown_reason(database):
    path, owner, _, _admin = database
    with pytest.raises(ApprovalError, match="reason"):
        invalidate_approval_requests(owner.id, "misc", database_path=path)


@pytest.mark.parametrize(
    "payload",
    [
        {"password": "do-not-store"},
        {"nested": {"api_token": "do-not-store"}},
        {"authorization": "Bearer do-not-store"},
        {"credential": "do-not-store"},
    ],
)
def test_approval_payload_rejects_secret_fields(database, payload):
    path, owner, _, _admin = database
    with pytest.raises(ApprovalError, match="secret fields"):
        create_approval_request(owner.id, make_intent(owner.id, payload=payload), database_path=path)


def test_approval_payload_allows_secure_secret_reference(database):
    path, owner, _, _admin = database
    request = create_approval_request(
        owner.id, make_intent(owner.id, payload={"password_ref": "secret-store:item-42"}),
        database_path=path,
    )
    assert request.status is ApprovalStatus.PENDING


def test_password_change_invalidates_outstanding_approvals(database):
    path, owner, _, _admin = database
    request = create_approval_request(owner.id, make_intent(owner.id), database_path=path)
    assert change_user_password(
        owner.id,
        "a-long-test-password-123",
        "a-new-long-test-password-456",
        database_path=path,
    )
    updated = get_approval_request(request.approval_id, owner.id, database_path=path)
    assert updated is not None
    assert updated.status is ApprovalStatus.INVALIDATED

def test_game_server_endpoint_approval_requires_active_admin_and_is_revocable(database):
    path, owner, other, admin = database
    intent = make_intent(
        owner.id,
        operation="game_server.endpoint.approve",
        payload={
            "protocol": "minecraft-java-status",
            "transport": "tcp",
            "hostname": "8.8.8.8",
            "port": 25565,
        },
    )
    request = create_approval_request(owner.id, intent, expires_in_seconds=3600, database_path=path)

    with pytest.raises(ApprovalError, match="active administrator"):
        decide_approval_request(
            request.approval_id, owner.id, approve=True, actor_user_id=other.id,
            database_path=path,
        )

    approved = decide_approval_request(
        request.approval_id, owner.id, approve=True, actor_user_id=admin.id,
        database_path=path,
    )
    assert approved.status is ApprovalStatus.APPROVED
    assert approved.decided_by_user_id == admin.id

    matches = find_approved_requests(owner.id, intent.canonical_digest(), database_path=path)
    assert [item.approval_id for item in matches] == [request.approval_id]

    assert revoke_approval_request(
        request.approval_id, owner.id, actor_user_id=admin.id, database_path=path
    )
    assert find_approved_requests(owner.id, intent.canonical_digest(), database_path=path) == []


def test_owner_cannot_self_approve_game_server_endpoint(database):
    path, owner, _other, _admin = database
    intent = make_intent(
        owner.id,
        operation="game_server.endpoint.approve",
        payload={
            "protocol": "minecraft-java-status",
            "transport": "tcp",
            "hostname": "8.8.8.8",
            "port": 25565,
        },
    )
    request = create_approval_request(owner.id, intent, database_path=path)

    with pytest.raises(ApprovalError, match="active administrator"):
        decide_approval_request(request.approval_id, owner.id, approve=True, database_path=path)


def test_approved_endpoint_lookup_is_exact_and_owner_scoped(database):
    path, owner, other, admin = database
    intent = make_intent(
        owner.id,
        operation="game_server.endpoint.approve",
        payload={
            "protocol": "minecraft-java-status",
            "transport": "tcp",
            "hostname": "8.8.8.8",
            "port": 25565,
        },
    )
    request = create_approval_request(owner.id, intent, expires_in_seconds=3600, database_path=path)
    decide_approval_request(
        request.approval_id, owner.id, approve=True, actor_user_id=admin.id,
        database_path=path,
    )

    assert find_approved_requests(owner.id, intent.canonical_digest(), database_path=path)
    assert find_approved_requests(other.id, intent.canonical_digest(), database_path=path) == []
    assert find_approved_requests(owner.id, "0" * 64, database_path=path) == []
