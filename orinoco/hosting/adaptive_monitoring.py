"""Policy primitives for adaptive, time-limited hosting diagnostics.

This module is deliberately side-effect free. Persistence, Discord delivery and
collector execution are separate integration layers and must enforce this policy
again at their own boundaries.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Iterable


BASELINE_INTERVAL_SECONDS = 300
BASELINE_RETENTION_DAYS = 7
PROACTIVE_INTERVAL_SECONDS = 60
PROACTIVE_RETENTION_DAYS = 3
MAX_APPROVAL_DURATION = timedelta(days=7)
RECOVERY_SUCCESS_COUNT = 3

ALLOWED_DIAGNOSTIC_CATEGORIES = frozenset({
    "panel_status",
    "game_probe",
    "console_excerpt",
    "approved_server_files",
    "container_readonly",
    "host_metrics",
})


class MonitoringState(StrEnum):
    STABLE = "stable"
    SUSPECTED = "suspected"
    AWAITING_OWNER_APPROVAL = "awaiting_owner_approval"
    AWAITING_STAFF_APPROVAL = "awaiting_staff_approval"
    INVESTIGATING = "investigating"
    RECOVERY_CHECK = "recovery_check"
    EXPIRED = "expired"
    DEFERRED_RESOURCE_PRESSURE = "deferred_resource_pressure"
    ESCALATED_TO_STAFF = "escalated_to_staff"


class ApprovalActor(StrEnum):
    OWNER = "owner"
    STAFF = "staff"


@dataclass(frozen=True, slots=True)
class MonitoringProfile:
    heartbeat_interval_seconds: int
    retention_days: int


def monitoring_profile(*, proactive_enabled: bool) -> MonitoringProfile:
    """Return agreed compact-snapshot defaults for the selected monitoring mode."""
    if proactive_enabled:
        return MonitoringProfile(PROACTIVE_INTERVAL_SECONDS, PROACTIVE_RETENTION_DAYS)
    return MonitoringProfile(BASELINE_INTERVAL_SECONDS, BASELINE_RETENTION_DAYS)


@dataclass(frozen=True, slots=True)
class Observation:
    source: str
    healthy: bool | None
    observed_at: datetime
    critical: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.source, str) or not self.source or len(self.source) > 64:
            raise ValueError("Observation source is invalid.")
        if self.healthy not in {True, False, None} or not isinstance(self.critical, bool):
            raise ValueError("Observation health flags are invalid.")
        if not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("Observation timestamp must include a timezone.")


@dataclass(frozen=True, slots=True)
class IncidentAssessment:
    state: MonitoringState
    unhealthy_sources: tuple[str, ...]
    unknown_sources: tuple[str, ...]
    reason: str


def assess_observations(
    observations: Iterable[Observation],
    *,
    now: datetime | None = None,
    freshness: timedelta = timedelta(minutes=10),
) -> IncidentAssessment:
    """Require corroboration or one explicitly critical signal to raise an incident."""
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Assessment time must include a timezone.")
    if freshness <= timedelta(0) or freshness > timedelta(days=1):
        raise ValueError("Freshness window is outside the supported range.")

    fresh: dict[str, Observation] = {}
    unknown: list[str] = []
    for item in observations:
        age = current - item.observed_at.astimezone(UTC)
        if age < timedelta(0) or age > freshness:
            unknown.append(item.source)
            continue
        # A source contributes at most one vote; the newest observation wins.
        previous = fresh.get(item.source)
        if previous is None or item.observed_at > previous.observed_at:
            fresh[item.source] = item

    unhealthy = tuple(sorted(source for source, item in fresh.items() if item.healthy is False))
    unknown.extend(source for source, item in fresh.items() if item.healthy is None)
    critical = any(fresh[source].critical for source in unhealthy)
    if critical or len(unhealthy) >= 2:
        return IncidentAssessment(
            MonitoringState.SUSPECTED, unhealthy, tuple(sorted(set(unknown))),
            "critical_signal" if critical else "corroborated_unhealthy_sources",
        )
    if not unhealthy and fresh and all(item.healthy is True for item in fresh.values()):
        return IncidentAssessment(MonitoringState.STABLE, (), tuple(sorted(set(unknown))), "fresh_sources_healthy")
    return IncidentAssessment(
        MonitoringState.STABLE, unhealthy, tuple(sorted(set(unknown))),
        "insufficient_evidence",
    )


@dataclass(frozen=True, slots=True)
class DiagnosticApproval:
    tenant_id: int
    server_identifier: str
    actor: ApprovalActor
    approver_id: str
    reason: str
    categories: frozenset[str]
    approved_at: datetime
    expires_at: datetime
    approval_id: str

    def __post_init__(self) -> None:
        if isinstance(self.tenant_id, bool) or not isinstance(self.tenant_id, int) or self.tenant_id <= 0:
            raise ValueError("Approval tenant is invalid.")
        if not isinstance(self.server_identifier, str) or not self.server_identifier.isascii() or not self.server_identifier.isalnum() or not 1 <= len(self.server_identifier) <= 64:
            raise ValueError("Approval server identifier is invalid.")
        if not isinstance(self.actor, ApprovalActor):
            raise ValueError("Approval actor type is invalid.")
        if not self.approver_id or len(self.approver_id) > 128:
            raise ValueError("Approval actor identity is invalid.")
        if not self.reason.strip() or len(self.reason) > 500:
            raise ValueError("Approval reason is invalid.")
        if not self.approval_id or len(self.approval_id) > 128:
            raise ValueError("Approval reference is invalid.")
        if not self.categories or not self.categories <= ALLOWED_DIAGNOSTIC_CATEGORIES:
            raise ValueError("Approval contains an unsupported diagnostic category.")
        if self.approved_at.tzinfo is None or self.approved_at.utcoffset() is None:
            raise ValueError("Approval timestamp must include a timezone.")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("Approval expiry must include a timezone.")
        duration = self.expires_at - self.approved_at
        if duration <= timedelta(0) or duration > MAX_APPROVAL_DURATION:
            raise ValueError("Approval duration must be between zero and seven days.")


def create_diagnostic_approval(
    *,
    tenant_id: int,
    server_identifier: str,
    actor: ApprovalActor,
    approver_id: str,
    reason: str,
    categories: Iterable[str],
    approved_at: datetime,
    duration: timedelta,
    approval_id: str,
    customer_consent_required: bool = True,
) -> DiagnosticApproval:
    """Validate a scoped owner/staff approval; staff cannot override required consent."""
    if not isinstance(actor, ApprovalActor):
        raise ValueError("Approval actor type is invalid.")
    if isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0:
        raise ValueError("Approval tenant is invalid.")
    if not isinstance(customer_consent_required, bool):
        raise ValueError("Customer-consent policy flag must be boolean.")
    if actor is ApprovalActor.STAFF and not customer_consent_required:
        raise PermissionError("Staff authorisation cannot waive customer consent.")
    if duration <= timedelta(0) or duration > MAX_APPROVAL_DURATION:
        raise ValueError("Approval duration must be between zero and seven days.")
    selected = frozenset(categories)
    return DiagnosticApproval(
        tenant_id=tenant_id,
        server_identifier=server_identifier,
        actor=actor,
        approver_id=approver_id,
        reason=reason,
        categories=selected,
        approved_at=approved_at,
        expires_at=approved_at + duration,
        approval_id=approval_id,
    )


def diagnostic_collection_allowed(
    approval: DiagnosticApproval | None,
    *,
    tenant_id: int,
    server_identifier: str,
    category: str,
    now: datetime | None = None,
    resource_pressure: bool = False,
    staff_authorization: DiagnosticApproval | None = None,
    require_staff_authorization: bool = False,
) -> bool:
    """Require customer consent; optionally require a separate active staff authorisation."""
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Collection time must include a timezone.")
    if not isinstance(require_staff_authorization, bool):
        raise ValueError("Staff-authorisation requirement must be boolean.")
    if (
        approval is None
        or approval.actor is not ApprovalActor.OWNER
        or resource_pressure
        or approval.tenant_id != tenant_id
        or approval.server_identifier != server_identifier
        or category not in approval.categories
        or not approval.approved_at <= current < approval.expires_at
    ):
        return False
    if not require_staff_authorization:
        return True
    return bool(
        staff_authorization is not None
        and staff_authorization.actor is ApprovalActor.STAFF
        and staff_authorization.tenant_id == tenant_id
        and staff_authorization.server_identifier == server_identifier
        and category in staff_authorization.categories
        and approval.approved_at <= staff_authorization.approved_at <= current
        and current < staff_authorization.expires_at
        and staff_authorization.expires_at <= approval.expires_at
    )


def recovery_state(
    *,
    current_state: MonitoringState,
    consecutive_healthy_checks: int,
    now: datetime | None = None,
    approval: DiagnosticApproval | None = None,
) -> MonitoringState:
    """Require multiple successful checks; expiry always ends elevated collection."""
    if consecutive_healthy_checks < 0:
        raise ValueError("Healthy check count cannot be negative.")
    current = now or datetime.now(UTC)
    if approval is not None and current >= approval.expires_at and current_state in {
        MonitoringState.INVESTIGATING,
        MonitoringState.RECOVERY_CHECK,
    }:
        return MonitoringState.EXPIRED
    if current_state not in {MonitoringState.INVESTIGATING, MonitoringState.RECOVERY_CHECK}:
        return current_state
    if consecutive_healthy_checks >= RECOVERY_SUCCESS_COUNT:
        return MonitoringState.STABLE
    return MonitoringState.RECOVERY_CHECK
