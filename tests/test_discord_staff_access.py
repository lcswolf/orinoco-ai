"""Security tests for explicit Discord community staff grant evaluation."""

from datetime import UTC, datetime, timedelta

import pytest

from orinoco.discord.staff_access import StaffGrant, evaluate_staff_grant


NOW = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)


def _grant(**changes):
    values = {
        "grant_id": "grant-1",
        "discord_user_id": "123456789012345678",
        "tenant_id": "customer-42",
        "scope": "selected",
        "resource_ids": frozenset({"server-a"}),
        "capabilities": frozenset({"server.status", "support.ask"}),
        "granted_by": "owner-admin-1",
    }
    values.update(changes)
    return StaffGrant(**values)


def _check(grant, **changes):
    values = {
        "discord_user_id": "123456789012345678",
        "tenant_id": "customer-42",
        "resource_id": "server-a",
        "capability": "support.ask",
        "now": NOW,
    }
    values.update(changes)
    return evaluate_staff_grant(grant, **values)


def test_selected_scope_allows_only_exact_resource_and_capability():
    assert _check(_grant()).allowed
    assert _check(_grant(), resource_id="server-b").reason == "resource_not_granted"
    assert _check(_grant(), capability="server.restart").reason == "capability_not_granted"


def test_all_scope_is_explicit_and_still_tenant_bounded():
    grant = _grant(scope="all", resource_ids=frozenset())
    assert _check(grant, resource_id="server-not-in-list").allowed
    assert _check(grant, tenant_id="another-customer").reason == "tenant_mismatch"
    assert _check(_grant(scope="all", resource_ids=frozenset({"server-a"}))).reason == (
        "all_scope_must_not_carry_allowlist"
    )


def test_selected_and_delegated_empty_scopes_deny():
    assert _check(_grant(scope="selected", resource_ids=frozenset())).reason == "empty_resource_scope"
    assert _check(_grant(scope="delegated", resource_ids=frozenset())).reason == "empty_resource_scope"


def test_delegated_scope_is_exact_resource_only():
    grant = _grant(scope="delegated", resource_ids=frozenset({"server-a"}))
    assert _check(grant).allowed
    assert _check(grant, resource_id="server-b").reason == "resource_not_granted"


@pytest.mark.parametrize("grant,reason", [
    (None, "grant_missing"),
    (_grant(revoked_at=NOW - timedelta(seconds=1)), "grant_revoked"),
    (_grant(expires_at=NOW), "grant_expired"),
    (_grant(expires_at=NOW - timedelta(seconds=1)), "grant_expired"),
])
def test_missing_revoked_and_expired_grants_fail_closed(grant, reason):
    assert _check(grant).reason == reason


def test_actor_mismatch_and_unknown_or_missing_scope_deny():
    assert _check(_grant(), discord_user_id="999").reason == "actor_mismatch"
    assert _check(_grant(scope="invalid")).reason == "unknown_scope"


def test_naive_expiry_and_naive_evaluation_time_deny():
    assert _check(_grant(expires_at=datetime(2026, 12, 19))).reason == "invalid_grant_expiry"
    assert _check(_grant(), now=datetime(2026, 12, 18, 20, 0)).reason == "invalid_evaluation_time"
