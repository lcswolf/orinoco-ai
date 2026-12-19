"""Fail-closed policy evaluation for explicit Discord community staff grants.

Persistence, grant administration and audit are handled by the Admin/DB layers.
This module is deliberately side-effect free and never treats guild membership,
guild ownership or display names as authorization evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from datetime import UTC, datetime
from typing import Literal


StaffScope = Literal["all", "selected", "delegated"]


@dataclass(frozen=True, slots=True)
class StaffGrant:
    """One explicit Orinoco-issued staff grant for a single tenant boundary."""

    grant_id: str
    discord_user_id: str
    tenant_id: str
    scope: StaffScope
    resource_ids: frozenset[str]
    capabilities: frozenset[str]
    granted_by: str
    expires_at: datetime | None = None
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class StaffAccessDecision:
    """Non-sensitive authorization result suitable for audit."""

    allowed: bool
    reason: str


def _is_string_frozenset(value: object, *, allow_empty: bool = False) -> bool:
    """Validate runtime containers; dataclass annotations are not enforcement."""
    return (
        isinstance(value, frozenset)
        and (allow_empty or bool(value))
        and all(isinstance(item, str) and bool(item.strip()) for item in value)
    )


def evaluate_staff_grant(
    grant: StaffGrant | None,
    *,
    discord_user_id: str,
    tenant_id: str,
    resource_id: str,
    capability: str,
    now: datetime | None = None,
) -> StaffAccessDecision:
    """Evaluate one explicit grant against the exact actor, tenant and resource.

    Missing, malformed, expired, revoked or mismatched facts deny. The all-server
    scope is still bounded by the grant's tenant and is never inferred from a
    Discord guild role or owner flag.
    """
    if grant is None:
        return StaffAccessDecision(False, "grant_missing")
    if not isinstance(grant, StaffGrant):
        return StaffAccessDecision(False, "grant_malformed")
    if not all(isinstance(value, str) and value.strip() for value in (
        grant.grant_id, grant.discord_user_id, grant.tenant_id,
        grant.granted_by, discord_user_id, tenant_id, resource_id, capability,
    )):
        return StaffAccessDecision(False, "authorization_facts_missing")
    if not isinstance(grant.scope, str) or grant.scope not in {"all", "selected", "delegated"}:
        return StaffAccessDecision(False, "unknown_scope")
    if not _is_string_frozenset(grant.resource_ids, allow_empty=True):
        return StaffAccessDecision(False, "invalid_resource_scope")
    if not _is_string_frozenset(grant.capabilities):
        return StaffAccessDecision(False, "invalid_capability_scope")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", grant.tenant_id) or not re.fullmatch(
        r"[1-9][0-9]{0,19}", tenant_id
    ):
        return StaffAccessDecision(False, "invalid_tenant_id")
    if grant.discord_user_id != discord_user_id:
        return StaffAccessDecision(False, "actor_mismatch")
    if grant.tenant_id != tenant_id:
        return StaffAccessDecision(False, "tenant_mismatch")
    if grant.revoked_at is not None:
        return StaffAccessDecision(False, "grant_revoked")

    instant = now or datetime.now(UTC)
    if not isinstance(instant, datetime) or instant.tzinfo is None or instant.utcoffset() is None:
        return StaffAccessDecision(False, "invalid_evaluation_time")
    if grant.expires_at is not None:
        if not isinstance(grant.expires_at, datetime) or grant.expires_at.tzinfo is None or grant.expires_at.utcoffset() is None:
            return StaffAccessDecision(False, "invalid_grant_expiry")
        if grant.expires_at <= instant:
            return StaffAccessDecision(False, "grant_expired")

    if capability not in grant.capabilities:
        return StaffAccessDecision(False, "capability_not_granted")

    if grant.scope == "all":
        if grant.resource_ids:
            return StaffAccessDecision(False, "all_scope_must_not_carry_allowlist")
        return StaffAccessDecision(True, "authorized_all_within_tenant")
    if grant.scope in {"selected", "delegated"}:
        if not grant.resource_ids:
            return StaffAccessDecision(False, "empty_resource_scope")
        if resource_id not in grant.resource_ids:
            return StaffAccessDecision(False, "resource_not_granted")
        return StaffAccessDecision(True, f"authorized_{grant.scope}_resource")
    return StaffAccessDecision(False, "unknown_scope")


def evaluate_staff_delegation(
    grantor: StaffGrant | None,
    *,
    tenant_id: str,
    target_role: str,
    target_scope: str,
    resource_ids: frozenset[str],
    capabilities: frozenset[str],
    now: datetime | None = None,
) -> StaffAccessDecision:
    """Ensure a staff grantor can delegate only a strict subset of current authority.

    Staff delegation is always resource-specific and can never create an
    installation-wide or tenant-wide grant. Role labels do not confer authority;
    this path only permits the Staff label to avoid implying role escalation.
    """
    if grantor is None:
        return StaffAccessDecision(False, "grantor_missing")
    if not isinstance(grantor, StaffGrant):
        return StaffAccessDecision(False, "grantor_malformed")
    if not isinstance(grantor.scope, str) or grantor.scope not in {"all", "selected", "delegated"}:
        return StaffAccessDecision(False, "grantor_scope_invalid")
    if not _is_string_frozenset(grantor.resource_ids, allow_empty=True):
        return StaffAccessDecision(False, "grantor_resource_scope_invalid")
    if not _is_string_frozenset(grantor.capabilities):
        return StaffAccessDecision(False, "grantor_capability_scope_invalid")
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        return StaffAccessDecision(False, "tenant_missing")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", tenant_id) or not isinstance(grantor.tenant_id, str) or not re.fullmatch(
        r"[1-9][0-9]{0,19}", grantor.tenant_id
    ):
        return StaffAccessDecision(False, "invalid_tenant_id")
    if grantor.tenant_id != tenant_id:
        return StaffAccessDecision(False, "tenant_mismatch")
    if grantor.revoked_at is not None:
        return StaffAccessDecision(False, "grantor_revoked")
    instant = now or datetime.now(UTC)
    if not isinstance(instant, datetime) or instant.tzinfo is None or instant.utcoffset() is None:
        return StaffAccessDecision(False, "invalid_evaluation_time")
    if grantor.expires_at is not None:
        if not isinstance(grantor.expires_at, datetime) or grantor.expires_at.tzinfo is None or grantor.expires_at.utcoffset() is None:
            return StaffAccessDecision(False, "invalid_grantor_expiry")
        if grantor.expires_at <= instant:
            return StaffAccessDecision(False, "grantor_expired")
    if "staff.delegate" not in grantor.capabilities:
        return StaffAccessDecision(False, "delegation_capability_missing")
    if target_role != "staff":
        return StaffAccessDecision(False, "role_escalation_denied")
    if not isinstance(target_scope, str) or target_scope not in {"selected", "delegated"}:
        return StaffAccessDecision(False, "delegated_scope_must_be_resource_scoped")
    if not _is_string_frozenset(resource_ids):
        return StaffAccessDecision(False, "invalid_resource_scope")
    if not _is_string_frozenset(capabilities):
        return StaffAccessDecision(False, "invalid_capability_scope")
    if not capabilities.issubset(grantor.capabilities):
        return StaffAccessDecision(False, "capability_escalation_denied")
    if grantor.scope == "all":
        if grantor.resource_ids:
            return StaffAccessDecision(False, "grantor_all_scope_malformed")
    elif grantor.scope in {"selected", "delegated"}:
        if not grantor.resource_ids:
            return StaffAccessDecision(False, "grantor_resource_scope_empty")
        if not resource_ids.issubset(grantor.resource_ids):
            return StaffAccessDecision(False, "resource_escalation_denied")
    else:
        return StaffAccessDecision(False, "grantor_scope_invalid")
    return StaffAccessDecision(True, "delegation_within_grantor_authority")
