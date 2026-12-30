"""Convert completed read-only investigations into safe diagnostic envelopes.

This is a pure adapter: it performs no collection, persistence, network access,
or authorisation. Callers must pass the trusted tenant/server scope and an
already-authorised InvestigationReport.
"""
from __future__ import annotations

from datetime import datetime, timezone

from orinoco.game_servers.diagnostic_bundle import DiagnosticBundle, DiagnosticEvidence
from orinoco.investigation.coordinator import InvestigationReport

_STATUS_OUTCOME = {
    "healthy": "healthy",
    "degraded": "warning",
    "unhealthy": "failed",
    "unknown": "unavailable",
    "unsupported": "not_configured",
    "permission_denied": "denied",
    "timed_out": "unavailable",
}


def bundle_from_investigation(
    report: InvestigationReport,
    *,
    correlation_id: str,
    tenant_id: int,
    server_identifier: str,
    window_start: datetime,
    window_end: datetime,
    created_at: datetime | None = None,
    node_reference: str | None = None,
) -> DiagnosticBundle:
    """Build a bounded envelope without copying report details or free text."""
    if not isinstance(report, InvestigationReport) or not report.steps:
        raise ValueError("A completed investigation report is required.")
    created = created_at or datetime.now(timezone.utc)
    evidence = tuple(
        DiagnosticEvidence(
            source="application",
            outcome=_STATUS_OUTCOME[step.result.status],
            observed_at=step.result.observed_at,
            confidence=0.8 if step.result.status in {"healthy", "degraded", "unhealthy"} else 0.5,
            completeness=1.0,
            summary_code=f"investigation.{step.result.status}",
        )
        for step in report.steps
    )
    return DiagnosticBundle(
        correlation_id=correlation_id,
        tenant_id=tenant_id,
        server_identifier=server_identifier,
        window_start=window_start,
        window_end=window_end,
        created_at=created,
        evidence=evidence,
        node_reference=node_reference,
    )
