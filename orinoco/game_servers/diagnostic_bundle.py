"""Versioned, bounded evidence envelope for correlated game-server diagnostics.

The envelope contains references and safe classifications only. It deliberately
does not accept raw logs, credentials, arbitrary provider payloads or customer
message content. Collection and tenant authorisation remain the caller's job.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

SCHEMA_VERSION = 1
MAX_EVIDENCE_RECORDS = 64
MAX_WINDOW = timedelta(hours=24)
MAX_CLOCK_SKEW = timedelta(minutes=5)

EvidenceSource = Literal[
    "external_probe",
    "game_panel",
    "console_snapshot",
    "host_worker",
    "container_runtime",
    "application",
]
EvidenceOutcome = Literal[
    "healthy", "warning", "failed", "unavailable", "denied", "stale", "not_configured"
]

_SOURCES = frozenset({
    "external_probe", "game_panel", "console_snapshot",
    "host_worker", "container_runtime", "application",
})
_OUTCOMES = frozenset({
    "healthy", "warning", "failed", "unavailable", "denied", "stale", "not_configured",
})
_REFERENCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SERVER_ID_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
_CORRELATION_RE = re.compile(r"^[a-f0-9]{32}$")
_CODE_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


def _aware(value: object, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware.")
    return value.astimezone(timezone.utc)


def _ratio(value: object, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not 0.0 <= value <= 1.0
    ):
        raise ValueError(f"{name} must be finite and between 0 and 1.")
    return float(value)


@dataclass(frozen=True, slots=True)
class DiagnosticEvidence:
    """One source result with freshness and completeness metadata."""

    source: EvidenceSource
    outcome: EvidenceOutcome
    observed_at: datetime
    confidence: float
    completeness: float
    summary_code: str
    evidence_ref: str | None = None
    age_seconds: int | None = None
    collection_duration_ms: int | None = None
    truncated: bool = False

    def __post_init__(self) -> None:
        if self.source not in _SOURCES:
            raise ValueError("Unsupported diagnostic evidence source.")
        if self.outcome not in _OUTCOMES:
            raise ValueError("Unsupported diagnostic evidence outcome.")
        _aware(self.observed_at, "Evidence timestamp")
        _ratio(self.confidence, "Evidence confidence")
        _ratio(self.completeness, "Evidence completeness")
        if not isinstance(self.summary_code, str) or not _CODE_RE.fullmatch(self.summary_code):
            raise ValueError("Evidence summary must be a bounded code, not free text.")
        if self.evidence_ref is not None and (
            not isinstance(self.evidence_ref, str)
            or not _REFERENCE_RE.fullmatch(self.evidence_ref)
        ):
            raise ValueError("Evidence reference is invalid.")
        for name, value, maximum in (
            ("age_seconds", self.age_seconds, 604800),
            ("collection_duration_ms", self.collection_duration_ms, 300000),
        ):
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= maximum
            ):
                raise ValueError(f"{name} is outside its supported bounds.")
        if not isinstance(self.truncated, bool):
            raise ValueError("Evidence truncation flag must be boolean.")


@dataclass(frozen=True, slots=True)
class DiagnosticBundle:
    """Tenant-scoped incident evidence envelope; never a raw diagnostic archive."""

    correlation_id: str
    tenant_id: int
    server_identifier: str
    window_start: datetime
    window_end: datetime
    created_at: datetime
    evidence: tuple[DiagnosticEvidence, ...]
    node_reference: str | None = None
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if isinstance(self.schema_version, bool) or not isinstance(self.schema_version, int) or self.schema_version != SCHEMA_VERSION:
            raise ValueError("Unsupported diagnostic bundle schema version.")
        if not isinstance(self.correlation_id, str) or not _CORRELATION_RE.fullmatch(self.correlation_id):
            raise ValueError("Diagnostic correlation ID must be 32 lowercase hex characters.")
        if isinstance(self.tenant_id, bool) or not isinstance(self.tenant_id, int) or self.tenant_id <= 0:
            raise ValueError("Diagnostic tenant identity is invalid.")
        if not isinstance(self.server_identifier, str) or not _SERVER_ID_RE.fullmatch(self.server_identifier):
            raise ValueError("Diagnostic server identity is invalid.")
        start = _aware(self.window_start, "Window start")
        end = _aware(self.window_end, "Window end")
        _aware(self.created_at, "Bundle creation time")
        if end < start or end - start > MAX_WINDOW:
            raise ValueError("Diagnostic window is invalid or exceeds 24 hours.")
        if not isinstance(self.evidence, tuple) or len(self.evidence) > MAX_EVIDENCE_RECORDS:
            raise ValueError("Diagnostic evidence must be a tuple of at most 64 records.")
        if any(not isinstance(item, DiagnosticEvidence) for item in self.evidence):
            raise TypeError("Diagnostic bundle contains an invalid evidence record.")
        lower = start - MAX_CLOCK_SKEW
        upper = end + MAX_CLOCK_SKEW
        if any(not lower <= _aware(item.observed_at, "Evidence timestamp") <= upper for item in self.evidence):
            raise ValueError("Evidence timestamp falls outside the incident window and clock-skew allowance.")
        if self.node_reference is not None and (
            not isinstance(self.node_reference, str)
            or not _REFERENCE_RE.fullmatch(self.node_reference)
        ):
            raise ValueError("Node reference is invalid.")

    def to_safe_dict(self) -> dict[str, object]:
        """Return a JSON-safe, allowlisted representation without raw evidence."""
        return {
            "schema_version": self.schema_version,
            "correlation_id": self.correlation_id,
            "tenant_id": self.tenant_id,
            "server_identifier": self.server_identifier,
            "node_reference": self.node_reference,
            "window_start": _aware(self.window_start, "Window start").isoformat(),
            "window_end": _aware(self.window_end, "Window end").isoformat(),
            "created_at": _aware(self.created_at, "Bundle creation time").isoformat(),
            "evidence": [
                {
                    "source": item.source,
                    "outcome": item.outcome,
                    "observed_at": _aware(item.observed_at, "Evidence timestamp").isoformat(),
                    "confidence": item.confidence,
                    "completeness": item.completeness,
                    "summary_code": item.summary_code,
                    "evidence_ref": item.evidence_ref,
                    "age_seconds": item.age_seconds,
                    "collection_duration_ms": item.collection_duration_ms,
                    "truncated": item.truncated,
                }
                for item in self.evidence
            ],
        }
