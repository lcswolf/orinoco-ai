from datetime import UTC, datetime, timedelta

import pytest

from orinoco.hosting.diagnostic_requests import (
    REQUEST_COOLDOWN,
    DiagnosticRequest,
    DiagnosticRequestState,
    evaluate_request_creation,
    transition_request,
)


NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)


def make_request(state=DiagnosticRequestState.PENDING_DELIVERY):
    return DiagnosticRequest(
        request_id="request-reference-12345",
        incident_key="incident-123",
        tenant_id=7,
        server_identifier="server123",
        reason="Investigate repeated unavailable checks",
        categories=frozenset({"panel_status", "host_metrics"}),
        created_at=NOW,
        expires_at=NOW + timedelta(hours=24),
        state=state,
    )


def test_request_allowed_when_no_previous_request():
    decision = evaluate_request_creation(
        tenant_id=7,
        server_identifier="server123",
        incident_key="incident-123",
        now=NOW,
        last_request_at=None,
    )
    assert decision.allowed
    assert decision.reason == "eligible"


def test_request_cooldown_applies_for_full_seven_days():
    last = NOW - REQUEST_COOLDOWN + timedelta(seconds=1)
    decision = evaluate_request_creation(
        tenant_id=7,
        server_identifier="server123",
        incident_key="incident-456",
        now=NOW,
        last_request_at=last,
    )
    assert not decision.allowed
    assert decision.reason == "server_cooldown_active"
    assert decision.retry_at == NOW + timedelta(seconds=1)


def test_request_allowed_at_exact_cooldown_boundary():
    decision = evaluate_request_creation(
        tenant_id=7,
        server_identifier="server123",
        incident_key="incident-456",
        now=NOW,
        last_request_at=NOW - REQUEST_COOLDOWN,
    )
    assert decision.allowed


def test_duplicate_incident_is_rejected_even_after_cooldown():
    decision = evaluate_request_creation(
        tenant_id=7,
        server_identifier="server123",
        incident_key="incident-123",
        now=NOW,
        last_request_at=NOW - timedelta(days=30),
        existing_incident_keys={"incident-123"},
    )
    assert not decision.allowed
    assert decision.reason == "incident_already_requested"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tenant_id": 0, "server_identifier": "server123", "incident_key": "i", "now": NOW, "last_request_at": None},
        {"tenant_id": 7, "server_identifier": "../bad", "incident_key": "i", "now": NOW, "last_request_at": None},
        {"tenant_id": 7, "server_identifier": "server123", "incident_key": "i", "now": datetime(2026, 1, 1), "last_request_at": None},
        {"tenant_id": 7, "server_identifier": "server123", "incident_key": "i", "now": NOW, "last_request_at": datetime(2026, 1, 1)},
    ],
)
def test_request_policy_rejects_invalid_scope_or_naive_timestamps(kwargs):
    with pytest.raises(ValueError):
        evaluate_request_creation(**kwargs)


def test_delivery_and_owner_response_transitions_are_explicit():
    pending = make_request()
    delivered = transition_request(pending, DiagnosticRequestState.DELIVERED)
    assert delivered.state is DiagnosticRequestState.DELIVERED
    assert transition_request(delivered, DiagnosticRequestState.APPROVED).state is DiagnosticRequestState.APPROVED
    assert transition_request(delivered, DiagnosticRequestState.DECLINED).state is DiagnosticRequestState.DECLINED
    assert transition_request(delivered, DiagnosticRequestState.STAFF_HELP_REQUESTED).state is DiagnosticRequestState.STAFF_HELP_REQUESTED


def test_failed_delivery_cannot_be_approved_or_retried_as_customer_response():
    failed = transition_request(make_request(), DiagnosticRequestState.DELIVERY_FAILED)
    with pytest.raises(ValueError, match="transition"):
        transition_request(failed, DiagnosticRequestState.APPROVED)


def test_terminal_request_cannot_be_reopened():
    approved = transition_request(
        transition_request(make_request(), DiagnosticRequestState.DELIVERED),
        DiagnosticRequestState.APPROVED,
    )
    with pytest.raises(ValueError, match="transition"):
        transition_request(approved, DiagnosticRequestState.DELIVERED)


def test_request_validates_categories_and_expiry():
    with pytest.raises(ValueError, match="categories"):
        DiagnosticRequest(
            request_id="request-reference-12345",
            incident_key="incident-123",
            tenant_id=7,
            server_identifier="server123",
            reason="Investigate",
            categories=frozenset({"arbitrary_file_read"}),
            created_at=NOW,
            expires_at=NOW + timedelta(hours=1),
            state=DiagnosticRequestState.PENDING_DELIVERY,
        )
