"""Tests for Orinoco's provider-neutral, fail-closed approval policy."""

from dataclasses import replace

import pytest

from orinoco.approvals.policy import (
    AuthorizationContext,
    OperationClass,
    OperationIntent,
    ProviderCapabilities,
    evaluate_policy,
)


@pytest.fixture
def valid_context() -> AuthorizationContext:
    return AuthorizationContext(
        requester_id="user-1",
        tenant_id="tenant-a",
        resource_tenant_id="tenant-a",
        provider_id="ptero",
        resource_id="server-1",
        operation="server.status",
        operation_class=OperationClass.READ_ONLY,
        required_capability="server_status",
        authenticated=True,
        provider_healthy=True,
        provider_permission=True,
        administrator_policy_allowed=True,
        customer_consent_active=True,
    )


@pytest.fixture
def capabilities() -> ProviderCapabilities:
    return ProviderCapabilities("ptero", "server-1", frozenset({"server_status", "file_write"}))


def make_intent(context, *, payload=None, policy_version="v1"):
    return OperationIntent(
        requester_id=context.requester_id,
        tenant_id=context.tenant_id,
        provider_id=context.provider_id,
        resource_id=context.resource_id,
        operation=context.operation,
        operation_class=context.operation_class,
        required_capability=context.required_capability,
        payload={} if payload is None else payload,
        policy_version=policy_version,
    )


def test_read_only_request_allowed_when_every_gate_passes(valid_context, capabilities):
    decision = evaluate_policy(valid_context, capabilities, make_intent(valid_context))
    assert decision.allowed is True
    assert decision.reason == "authorized"
    assert decision.approval_required is False


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("authenticated", None, "identity_not_verified"),
        ("authenticated", False, "identity_not_verified"),
        ("provider_healthy", None, "provider_unavailable"),
        ("provider_permission", False, "provider_permission_denied"),
        ("administrator_policy_allowed", None, "administrator_policy_denied"),
        ("customer_consent_active", False, "customer_consent_missing"),
        ("tenant_id", "tenant-b", "resource_tenant_mismatch"),
        ("required_capability", "unsupported", "provider_capability_unavailable"),
    ],
)
def test_missing_or_denied_fact_fails_closed(valid_context, capabilities, field, value, reason):
    context = replace(valid_context, **{field: value})
    # Tenant and capability are operation bindings; use a matching intent so
    # this test reaches the tenant/capability gate rather than the binding guard.
    intent_context = context if field in {"tenant_id", "required_capability"} else valid_context
    decision = evaluate_policy(context, capabilities, make_intent(intent_context))
    assert decision.allowed is False
    assert decision.reason == reason


def test_unknown_operation_class_fails_closed(valid_context, capabilities):
    context = replace(valid_context, operation_class="unexpected")
    assert evaluate_policy(context, capabilities, make_intent(valid_context)).reason == "unknown_operation_class"


def test_missing_capabilities_deny(valid_context):
    assert evaluate_policy(valid_context, None, make_intent(valid_context)).reason == "provider_capability_unavailable"


def test_capability_resource_or_provider_mismatch_denies(valid_context):
    intent = make_intent(valid_context)
    wrong_provider = ProviderCapabilities("other", "server-1", frozenset({"server_status"}))
    wrong_resource = ProviderCapabilities("ptero", "server-2", frozenset({"server_status"}))
    assert evaluate_policy(valid_context, wrong_provider, intent).allowed is False
    assert evaluate_policy(valid_context, wrong_resource, intent).allowed is False


def test_reversible_and_high_impact_operations_require_exact_approval(valid_context, capabilities):
    for operation_class in (OperationClass.REVERSIBLE, OperationClass.HIGH_IMPACT):
        context = replace(valid_context, operation_class=operation_class)
        intent = make_intent(context, payload={"target": "server-1", "change": "safe-test"})
        denied = evaluate_policy(context, capabilities, intent)
        assert denied.allowed is False
        assert denied.approval_required is True
        assert denied.reason == "approval_required_or_invalid"
        approved = evaluate_policy(
            replace(context, matching_approval_digest=intent.canonical_digest()),
            capabilities,
            intent,
        )
        assert approved.allowed is True
        assert approved.approval_required is True


def test_approval_digest_for_different_payload_does_not_authorize(valid_context, capabilities):
    context = replace(valid_context, operation_class=OperationClass.REVERSIBLE)
    intent = make_intent(context, payload={"path": "config.ini", "value": "approved"})
    altered = replace(intent, payload={"path": "config.ini", "value": "changed"})
    context_with_wrong_approval = replace(context, matching_approval_digest=altered.canonical_digest())
    decision = evaluate_policy(context_with_wrong_approval, capabilities, intent)
    assert decision.allowed is False
    assert decision.reason == "approval_required_or_invalid"


def test_context_cannot_be_swapped_after_intent_creation(valid_context, capabilities):
    intent = make_intent(valid_context)
    altered_context = replace(valid_context, operation="server.restart")
    decision = evaluate_policy(altered_context, capabilities, intent)
    assert decision.allowed is False
    assert decision.reason == "operation_context_mismatch"


def test_missing_intent_fails_closed(valid_context, capabilities):
    assert evaluate_policy(valid_context, capabilities, None).reason == "operation_intent_missing"


def test_consent_can_be_declared_not_required_for_policy_scoped_operation(valid_context, capabilities):
    context = replace(valid_context, consent_required=False, customer_consent_active=None)
    assert evaluate_policy(context, capabilities, make_intent(context)).allowed is True


def test_operation_digest_is_stable_and_binds_every_material_field():
    intent = OperationIntent(
        requester_id="user-1",
        tenant_id="tenant-a",
        provider_id="ptero",
        resource_id="server-1",
        operation="file.write",
        operation_class=OperationClass.REVERSIBLE,
        required_capability="file_write",
        payload={"path": "server.properties", "changes": {"motd": "hello"}},
        policy_version="v1",
    )
    original_digest = intent.canonical_digest()
    assert original_digest == intent.canonical_digest()
    intent.payload["changes"]["motd"] = "tampered"
    assert intent.canonical_digest() == original_digest
    assert intent.canonical_payload()["changes"]["motd"] == "hello"
    assert intent.canonical_digest() == replace(
        intent, payload={"changes": {"motd": "hello"}, "path": "server.properties"}
    ).canonical_digest()
    assert intent.canonical_digest() != replace(intent, resource_id="server-2").canonical_digest()
    assert intent.canonical_digest() != replace(intent, payload={"path": "server.properties"}).canonical_digest()
    assert intent.canonical_digest() != replace(intent, policy_version="v2").canonical_digest()
    assert intent.canonical_digest() != replace(intent, required_capability="file_read").canonical_digest()


def test_operation_digest_rejects_missing_binding_and_non_json_payload():
    intent = OperationIntent(
        requester_id="",
        tenant_id="tenant-a",
        provider_id="ptero",
        resource_id="server-1",
        operation="file.write",
        operation_class=OperationClass.REVERSIBLE,
        required_capability="file_write",
        payload={},
        policy_version="v1",
    )
    with pytest.raises(ValueError):
        intent.canonical_digest()
    with pytest.raises(ValueError):
        replace(intent, requester_id="user-1", payload={"bad": object()})


def test_provider_capability_scope_rejects_invalid_entries():
    with pytest.raises(ValueError):
        ProviderCapabilities("ptero", "server-1", frozenset({"server_status", ""}))
