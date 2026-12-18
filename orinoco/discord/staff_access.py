"""Fail-closed policy evaluation for explicit Discord community staff grants.

Persistence, grant administration and audit are handled by the Admin/DB layers.
This module is deliberately side-effect free and never treats guild membership,
guild ownership or display names as authorization evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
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
    if not all(isinstance(value, str) and value.strip() for value in (
        grant.grant_id, grant.discord_user_id, grant.tenant_id,
        grant.granted_by, discord_user_id, tenant_id, resource_id, capability,
    )):
        return StaffAccessDecision(False, "authorization_facts_missing")
    if grant.discord_user_id != discord_user_id:
        return StaffAccessDecision(False, "actor_mismatch")
    if grant.tenant_id != tenant_id:
        return StaffAccessDecision(False, "tenant_mismatch")
    if grant.revoked_at is not None:
        return StaffAccessDecision(False, "grant_revoked")

    instant = now or datetime.now(UTC)
    if instant.tzinfo is None or instant.utcoffset() is None:
        return StaffAccessDecision(False, "invalid_evaluation_time")
    if grant.expires_at is not None:
        if grant.expires_at.tzinfo is None or grant.expires_at.utcoffset() is None:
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
