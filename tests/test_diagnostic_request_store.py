from datetime import UTC, datetime, timedelta

import pytest

from orinoco.db import create_user, initialise_database
from orinoco.hosting.diagnostic_request_store import (
    create_diagnostic_request,
    get_diagnostic_request,
    transition_diagnostic_request,
)
from orinoco.hosting.diagnostic_requests import DiagnosticRequest, DiagnosticRequestState


NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)


def _request(tenant_id, *, incident="incident-1", request_id="request-reference-0001", created=NOW):
    return DiagnosticRequest(
        request_id=request_id,
        incident_key=incident,
        tenant_id=tenant_id,
        server_identifier="server123",
        reason="Investigate repeated failed health checks",
        categories=frozenset({"panel_status", "host_metrics"}),
        created_at=created,
        expires_at=created + timedelta(hours=24),
        state=DiagnosticRequestState.PENDING_DELIVERY,
    )


def _database(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    initialise_database(path)
    user = create_user(
        "diagnosticowner",
        "a-long-password-for-diagnostics-123",
        database_path=path,
    )
    return path, user.id


def test_store_persists_request_without_granting_consent(tmp_path):
    path, user_id = _database(tmp_path)
    request = _request(user_id)
    decision = create_diagnostic_request(request, now=NOW, database_path=path)
    assert decision.allowed
    stored = get_diagnostic_request(request.request_id, database_path=path)
    assert stored == request
    assert stored.state is DiagnosticRequestState.PENDING_DELIVERY


def test_store_enforces_server_cooldown_transactionally(tmp_path):
    path, user_id = _database(tmp_path)
    assert create_diagnostic_request(_request(user_id), now=NOW, database_path=path).allowed
    second = _request(
        user_id,
        incident="incident-2",
        request_id="request-reference-0002",
        created=NOW + timedelta(days=2),
    )
    decision = create_diagnostic_request(
        second,
        now=NOW + timedelta(days=2),
        database_path=path,
    )
    assert not decision.allowed
    assert decision.reason == "server_cooldown_active"
    assert decision.retry_at == NOW + timedelta(days=7)


def test_store_rejects_duplicate_incident_after_cooldown(tmp_path):
    path, user_id = _database(tmp_path)
    assert create_diagnostic_request(_request(user_id), now=NOW, database_path=path).allowed
    duplicate = _request(
        user_id,
        incident="incident-1",
        request_id="request-reference-0003",
        created=NOW + timedelta(days=8),
    )
    decision = create_diagnostic_request(
        duplicate,
        now=NOW + timedelta(days=8),
        database_path=path,
    )
    assert not decision.allowed
    assert decision.reason == "incident_already_requested"


def test_store_allows_only_explicit_delivery_then_owner_outcome_transitions(tmp_path):
    path, user_id = _database(tmp_path)
    request = _request(user_id)
    create_diagnostic_request(request, now=NOW, database_path=path)
    delivered = transition_diagnostic_request(
        request.request_id,
        DiagnosticRequestState.DELIVERED,
        now=NOW + timedelta(minutes=1),
        database_path=path,
    )
    assert delivered.state is DiagnosticRequestState.DELIVERED
    approved = transition_diagnostic_request(
        request.request_id,
        DiagnosticRequestState.APPROVED,
        now=NOW + timedelta(minutes=2),
        database_path=path,
    )
    assert approved.state is DiagnosticRequestState.APPROVED
    with pytest.raises(ValueError, match="transition"):
        transition_diagnostic_request(
            request.request_id,
            DiagnosticRequestState.DELIVERED,
            now=NOW + timedelta(minutes=3),
            database_path=path,
        )


def test_store_cannot_approve_request_that_was_not_delivered(tmp_path):
    path, user_id = _database(tmp_path)
    request = _request(user_id)
    create_diagnostic_request(request, now=NOW, database_path=path)
    with pytest.raises(ValueError, match="transition"):
        transition_diagnostic_request(
            request.request_id,
            DiagnosticRequestState.APPROVED,
            now=NOW + timedelta(minutes=1),
            database_path=path,
        )
