"""Security tests for explicit Discord community staff grant evaluation."""

from datetime import UTC, datetime, timedelta

import pytest

from orinoco.discord.staff_access import StaffGrant, evaluate_staff_grant


NOW = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)


def _grant(**changes):
    values = {
        "grant_id": "grant-1",
        "discord_user_id": "123456789012345678",
        "tenant_id": "42",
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
        "tenant_id": "42",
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
    assert _check(grant, tenant_id="999").reason == "tenant_mismatch"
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


def test_staff_delegation_requires_explicit_capability_and_is_resource_bounded():
    from orinoco.discord.staff_access import evaluate_staff_delegation

    grantor = _grant(
        scope="selected",
        resource_ids=frozenset({"server-a", "server-b"}),
        capabilities=frozenset({"support.ask", "server.status", "staff.delegate"}),
    )
    decision = evaluate_staff_delegation(
        grantor,
        tenant_id="42",
        target_role="staff",
        target_scope="delegated",
        resource_ids=frozenset({"server-a"}),
        capabilities=frozenset({"support.ask"}),
        now=NOW,
    )
    assert decision.allowed
    assert decision.reason == "delegation_within_grantor_authority"


def test_staff_cannot_delegate_all_servers_or_escalate_resource_capability_or_role():
    from orinoco.discord.staff_access import evaluate_staff_delegation

    grantor = _grant(
        scope="selected",
        resource_ids=frozenset({"server-a"}),
        capabilities=frozenset({"support.ask", "staff.delegate"}),
    )
    base = {
        "tenant_id": "42",
        "target_role": "staff",
        "target_scope": "delegated",
        "resource_ids": frozenset({"server-a"}),
        "capabilities": frozenset({"support.ask"}),
        "now": NOW,
    }
    assert evaluate_staff_delegation(
        grantor, **{**base, "target_scope": "all"}
    ).reason == "delegated_scope_must_be_resource_scoped"
    assert evaluate_staff_delegation(
        grantor, **{**base, "resource_ids": frozenset({"server-b"})}
    ).reason == "resource_escalation_denied"
    assert evaluate_staff_delegation(
        grantor, **{**base, "capabilities": frozenset({"server.restart"})}
    ).reason == "capability_escalation_denied"
    assert evaluate_staff_delegation(
        grantor, **{**base, "target_role": "admin"}
    ).reason == "role_escalation_denied"


def test_staff_delegation_is_tenant_bounded_and_denies_revoked_or_expired_grantors():
    from orinoco.discord.staff_access import evaluate_staff_delegation

    grantor = _grant(
        scope="all",
        resource_ids=frozenset(),
        capabilities=frozenset({"support.ask", "staff.delegate"}),
    )
    args = {
        "tenant_id": "42",
        "target_role": "staff",
        "target_scope": "selected",
        "resource_ids": frozenset({"server-z"}),
        "capabilities": frozenset({"support.ask"}),
        "now": NOW,
    }
    assert evaluate_staff_delegation(grantor, **{**args, "tenant_id": "999"}).reason == "tenant_mismatch"
    assert evaluate_staff_delegation(
        _grant(scope="all", resource_ids=frozenset(), capabilities=frozenset({"staff.delegate"}), revoked_at=NOW),
        **args,
    ).reason == "grantor_revoked"
    assert evaluate_staff_delegation(
        _grant(scope="all", resource_ids=frozenset(), capabilities=frozenset({"staff.delegate"}), expires_at=NOW),
        **args,
    ).reason == "grantor_expired"


def test_staff_without_delegation_capability_cannot_create_sub_grants():
    from orinoco.discord.staff_access import evaluate_staff_delegation

    grantor = _grant(
        scope="all",
        resource_ids=frozenset(),
        capabilities=frozenset({"support.ask"}),
    )
    decision = evaluate_staff_delegation(
        grantor,
        tenant_id="42",
        target_role="staff",
        target_scope="selected",
        resource_ids=frozenset({"server-a"}),
        capabilities=frozenset({"support.ask"}),
        now=NOW,
    )
    assert decision.reason == "delegation_capability_missing"


def test_policy_evaluator_rejects_noncanonical_tenant_identifiers():
    assert _check(_grant(tenant_id="customer-42")).reason == "invalid_tenant_id"
    assert _check(_grant(), tenant_id="customer-42").reason == "invalid_tenant_id"


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"capabilities": "support.ask"}, "invalid_capability_scope"),
        ({"capabilities": ["support.ask"]}, "invalid_capability_scope"),
        ({"capabilities": frozenset({"", "support.ask"})}, "invalid_capability_scope"),
        ({"resource_ids": "server-a"}, "invalid_resource_scope"),
        ({"resource_ids": ["server-a"]}, "invalid_resource_scope"),
        ({"resource_ids": frozenset({"", "server-a"})}, "invalid_resource_scope"),
        ({"scope": None}, "unknown_scope"),
        ({"scope": "ALL"}, "unknown_scope"),
    ],
)
def test_policy_evaluator_rejects_malformed_runtime_grant_fields(changes, reason):
    # frozen dataclasses and annotations do not validate values at runtime.
    grant = _grant(**changes)
    assert _check(grant).allowed is False
    assert _check(grant).reason == reason


def test_delegation_rejects_malformed_grantor_permission_containers():
    from orinoco.discord.staff_access import evaluate_staff_delegation

    base = {
        "tenant_id": "42",
        "target_role": "staff",
        "target_scope": "delegated",
        "resource_ids": frozenset({"server-a"}),
        "capabilities": frozenset({"support.ask"}),
        "now": NOW,
    }
    malformed_capabilities = _grant(
        scope="all", resource_ids=frozenset(),
        capabilities="support.ask",
    )
    malformed_resources = _grant(
        scope="selected", resource_ids="server-a",
        capabilities=frozenset({"support.ask", "staff.delegate"}),
    )
    assert evaluate_staff_delegation(
        malformed_capabilities, **base
    ).reason == "grantor_capability_scope_invalid"
    assert evaluate_staff_delegation(
        malformed_resources, **base
    ).reason == "grantor_resource_scope_invalid"


def test_staff_delegation_rejects_unhashable_scope_values_without_raising():
    from orinoco.discord.staff_access import evaluate_staff_delegation

    grantor = _grant(
        scope="all",
        resource_ids=frozenset(),
        capabilities=frozenset({"support.ask", "staff.delegate"}),
    )
    decision = evaluate_staff_delegation(
        grantor,
        tenant_id="42",
        target_role="staff",
        target_scope=["delegated"],
        resource_ids=frozenset({"server-a"}),
        capabilities=frozenset({"support.ask"}),
        now=NOW,
    )
    assert decision.allowed is False
    assert decision.reason == "delegated_scope_must_be_resource_scoped"
