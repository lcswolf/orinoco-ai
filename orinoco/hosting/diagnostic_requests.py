"""Pure policy for incident-bound enhanced-diagnostic consent requests.

This module does not send Discord messages or enable collection. Persistence and
delivery integrations must enforce the returned decision transactionally.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Iterable

from orinoco.hosting.adaptive_monitoring import ALLOWED_DIAGNOSTIC_CATEGORIES

REQUEST_COOLDOWN = timedelta(days=7)
MAX_REQUEST_REASON_CHARS = 500


class DiagnosticRequestState(StrEnum):
    PENDING_DELIVERY = "pending_delivery"
    DELIVERED = "delivered"
    APPROVED = "approved"
    DECLINED = "declined"
    STAFF_HELP_REQUESTED = "staff_help_requested"
    DELIVERY_FAILED = "delivery_failed"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class DiagnosticRequest:
    request_id: str
    incident_key: str
    tenant_id: int
    server_identifier: str
    reason: str
    categories: frozenset[str]
    created_at: datetime
    expires_at: datetime
    state: DiagnosticRequestState

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not 16 <= len(self.request_id) <= 128:
            raise ValueError("Diagnostic request reference is invalid.")
        if not isinstance(self.incident_key, str) or not 1 <= len(self.incident_key) <= 128:
            raise ValueError("Incident reference is invalid.")
        if isinstance(self.tenant_id, bool) or not isinstance(self.tenant_id, int) or self.tenant_id <= 0:
            raise ValueError("Diagnostic request tenant is invalid.")
        if (
            not isinstance(self.server_identifier, str)
            or not self.server_identifier.isascii()
            or not self.server_identifier.isalnum()
            or not 1 <= len(self.server_identifier) <= 64
        ):
            raise ValueError("Diagnostic request server is invalid.")
        if not isinstance(self.reason, str) or not self.reason.strip() or len(self.reason) > MAX_REQUEST_REASON_CHARS:
            raise ValueError("Diagnostic request reason is invalid.")
        if not self.categories or not self.categories <= ALLOWED_DIAGNOSTIC_CATEGORIES:
            raise ValueError("Diagnostic request categories are invalid.")
        if (
            not isinstance(self.created_at, datetime)
            or self.created_at.tzinfo is None
            or self.created_at.utcoffset() is None
            or not isinstance(self.expires_at, datetime)
            or self.expires_at.tzinfo is None
            or self.expires_at.utcoffset() is None
        ):
            raise ValueError("Diagnostic request timestamps must include a timezone.")
        if self.expires_at <= self.created_at:
            raise ValueError("Diagnostic request expiry must follow creation.")
        if not isinstance(self.state, DiagnosticRequestState):
            raise ValueError("Diagnostic request state is invalid.")


@dataclass(frozen=True, slots=True)
class RequestDecision:
    allowed: bool
    reason: str
    retry_at: datetime | None = None


def evaluate_request_creation(
    *,
    tenant_id: int,
    server_identifier: str,
    incident_key: str,
    now: datetime,
    last_request_at: datetime | None,
    existing_incident_keys: Iterable[str] = (),
) -> RequestDecision:
    """Enforce one request per incident and a seven-day tenant/server cooldown."""
    if isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0:
        raise ValueError("Diagnostic request tenant is invalid.")
    if (
        not isinstance(server_identifier, str)
        or not server_identifier.isascii()
        or not server_identifier.isalnum()
        or not 1 <= len(server_identifier) <= 64
    ):
        raise ValueError("Diagnostic request server is invalid.")
    if not isinstance(incident_key, str) or not 1 <= len(incident_key) <= 128:
        raise ValueError("Incident reference is invalid.")
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Request decision time must include a timezone.")
    if last_request_at is not None and (
        not isinstance(last_request_at, datetime)
        or last_request_at.tzinfo is None
        or last_request_at.utcoffset() is None
    ):
        raise ValueError("Last request time must include a timezone.")
    if incident_key in set(existing_incident_keys):
        return RequestDecision(False, "incident_already_requested")
    if last_request_at is not None:
        retry_at = last_request_at.astimezone(UTC) + REQUEST_COOLDOWN
        if now.astimezone(UTC) < retry_at:
            return RequestDecision(False, "server_cooldown_active", retry_at)
    return RequestDecision(True, "eligible")


def transition_request(
    request: DiagnosticRequest,
    next_state: DiagnosticRequestState,
) -> DiagnosticRequest:
    """Apply only valid delivery/customer response transitions."""
    allowed = {
        DiagnosticRequestState.PENDING_DELIVERY: {
            DiagnosticRequestState.DELIVERED,
            DiagnosticRequestState.DELIVERY_FAILED,
            DiagnosticRequestState.EXPIRED,
        },
        DiagnosticRequestState.DELIVERED: {
            DiagnosticRequestState.APPROVED,
            DiagnosticRequestState.DECLINED,
            DiagnosticRequestState.STAFF_HELP_REQUESTED,
            DiagnosticRequestState.EXPIRED,
        },
    }
    if next_state not in allowed.get(request.state, set()):
        raise ValueError("Diagnostic request transition is not permitted.")
    return DiagnosticRequest(
        request_id=request.request_id,
        incident_key=request.incident_key,
        tenant_id=request.tenant_id,
        server_identifier=request.server_identifier,
        reason=request.reason,
        categories=request.categories,
        created_at=request.created_at,
        expires_at=request.expires_at,
        state=next_state,
    )
