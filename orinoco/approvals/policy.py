"""Fail-closed authorization policy and immutable operation binding.

This module is deliberately side-effect free. It does not execute provider calls
or persist approvals; callers must obtain fresh, trusted facts from the auth,
consent, policy, provider and approval stores before evaluating a request.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class OperationClass(str, Enum):
    """Impact class used to select the minimum authorization requirements."""

    READ_ONLY = "read_only"
    REVERSIBLE = "reversible_change"
    HIGH_IMPACT = "high_impact"


@dataclass(frozen=True, slots=True)
class OperationIntent:
    """Exact operation proposal to bind an approval to a stable digest.

    The payload must already be resolved and validated by trusted application
    code. Model-provided identifiers are never authorization evidence.
    """
    requester_id: str
    tenant_id: str
    provider_id: str
    resource_id: str
    operation: str
    operation_class: OperationClass
    required_capability: str
    payload: dict[str, Any]
    policy_version: str
    _canonical_payload_json: str = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Snapshot the payload so later mutation cannot change approval binding."""
        if not isinstance(self.operation_class, OperationClass):
            raise ValueError("Operation intent has an unknown operation class.")
        if not isinstance(self.payload, dict):
            raise ValueError("Operation intent payload must be a JSON object.")
        try:
            encoded = json.dumps(
                self.payload, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Operation intent payload is not canonical JSON data.") from exc
        object.__setattr__(self, "_canonical_payload_json", encoded)

    def canonical_payload(self) -> dict[str, Any]:
        """Return a fresh copy of the exact payload snapshot used by the digest."""
        return json.loads(self._canonical_payload_json)

    def canonical_digest(self) -> str:
        """Return SHA-256 over a deterministic representation of the full intent."""
        if not all((self.requester_id, self.tenant_id, self.provider_id,
                    self.resource_id, self.operation, self.policy_version)):
            raise ValueError("Operation intent is missing a required binding.")
        document = {
            "requester_id": self.requester_id,
            "tenant_id": self.tenant_id,
            "provider_id": self.provider_id,
            "resource_id": self.resource_id,
            "operation": self.operation,
            "operation_class": self.operation_class.value,
            "required_capability": self.required_capability,
            "payload": json.loads(self._canonical_payload_json),
            "policy_version": self.policy_version,
        }
        try:
            encoded = json.dumps(
                document,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError("Operation intent payload is not canonical JSON data.") from exc
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """Capabilities explicitly declared by a provider adapter for one resource."""
    provider_id: str
    resource_id: str
    supported: frozenset[str]

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("Provider capability scope requires a provider ID.")
        if not isinstance(self.resource_id, str) or not self.resource_id.strip():
            raise ValueError("Provider capability scope requires a resource ID.")
        if not isinstance(self.supported, (set, frozenset, tuple, list)) or any(
            not isinstance(item, str) or not item.strip() for item in self.supported
        ):
            raise ValueError("Provider capabilities must be non-empty strings.")
        object.__setattr__(self, "supported", frozenset(self.supported))

    def supports(self, capability: str) -> bool:
        return bool(capability) and capability in self.supported


@dataclass(frozen=True, slots=True)
class AuthorizationContext:
    """Fresh authorization facts gathered outside the model and this evaluator."""
    requester_id: str | None
    tenant_id: str | None
    resource_tenant_id: str | None
    provider_id: str | None
    resource_id: str | None
    operation: str | None
    operation_class: OperationClass | None
    required_capability: str | None
    authenticated: bool | None
    provider_healthy: bool | None
    provider_permission: bool | None
    administrator_policy_allowed: bool | None
    customer_consent_active: bool | None
    consent_required: bool = True
    matching_approval_digest: str | None = None


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    """A compact, non-sensitive policy result suitable for audit and UI."""
    allowed: bool
    reason: str
    approval_required: bool = False


def _deny(reason: str, *, approval_required: bool = False) -> PolicyDecision:
    return PolicyDecision(False, reason, approval_required)


def evaluate_policy(
    context: AuthorizationContext,
    capabilities: ProviderCapabilities | None,
    intent: OperationIntent | None,
) -> PolicyDecision:
    """Evaluate supplied trusted facts; missing, stale or inconsistent facts deny."""
    required_strings = (
        context.requester_id,
        context.tenant_id,
        context.resource_tenant_id,
        context.provider_id,
        context.resource_id,
        context.operation,
        context.required_capability,
    )
    if any(not isinstance(value, str) or not value.strip() for value in required_strings):
        return _deny("missing_authorization_facts")
    if not isinstance(context.operation_class, OperationClass):
        return _deny("unknown_operation_class")
    if intent is None:
        return _deny("operation_intent_missing")
    try:
        intent_digest = intent.canonical_digest()
    except (TypeError, ValueError):
        return _deny("operation_intent_invalid")
    if (
        intent.requester_id != context.requester_id
        or intent.tenant_id != context.tenant_id
        or intent.provider_id != context.provider_id
        or intent.resource_id != context.resource_id
        or intent.operation != context.operation
        or intent.operation_class is not context.operation_class
        or intent.required_capability != context.required_capability
    ):
        return _deny("operation_context_mismatch")
    if context.authenticated is not True:
        return _deny("identity_not_verified")
    if context.tenant_id != context.resource_tenant_id:
        return _deny("resource_tenant_mismatch")
    if context.provider_healthy is not True:
        return _deny("provider_unavailable")
    if context.provider_permission is not True:
        return _deny("provider_permission_denied")
    if context.administrator_policy_allowed is not True:
        return _deny("administrator_policy_denied")
    if context.consent_required and context.customer_consent_active is not True:
        return _deny("customer_consent_missing")
    if (
        capabilities is None
        or capabilities.provider_id != context.provider_id
        or capabilities.resource_id != context.resource_id
        or not capabilities.supports(context.required_capability)
    ):
        return _deny("provider_capability_unavailable")

    approval_required = context.operation_class is not OperationClass.READ_ONLY
    if approval_required and context.matching_approval_digest != intent_digest:
        return _deny("approval_required_or_invalid", approval_required=True)
    return PolicyDecision(True, "authorized", approval_required=approval_required)
