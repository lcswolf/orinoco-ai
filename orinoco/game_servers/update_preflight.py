"""Read-only preflight for a proposed game-server update.

A successful preflight means an update may be shown to a customer for review.
It does not authorise execution, record customer approval, create a backup, or
perform any provider/server operation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from orinoco.game_servers.update_strategy import StrategyResolution, UpdateStrategy

TargetSourceKind = Literal["official_release_api", "trusted_repository_release", "operator"]
CompatibilityStatus = Literal["compatible", "incompatible", "unknown"]
PreflightStatus = Literal["ready_for_customer_review", "unknown", "blocked", "stale"]

_SCOPE_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


def _valid_public_https_url(value: object) -> bool:
    if not isinstance(value, str) or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def _aware(value: object) -> bool:
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() is not None
    )


@dataclass(frozen=True, slots=True)
class UpdatePreflightEvidence:
    """Bounded, already-verified facts required before presenting an update offer.

    Source URLs are provenance references only. They are never fetched or
    executed here. The caller must obtain facts through authorised adapters.
    """

    target_version: str
    target_source_kind: TargetSourceKind
    target_source_url: str
    target_fetched_at: datetime
    target_expires_at: datetime
    compatibility: CompatibilityStatus
    compatibility_source_url: str
    compatibility_checked_at: datetime
    preconditions_checked_at: datetime
    permissions_verified: bool
    required_disk_bytes: int
    available_disk_bytes: int
    backup_capable: bool
    preservation_scope: tuple[str, ...]
    preservation_verified: bool
    rollback_available: bool
    rollback_method: str
    expected_downtime_seconds: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.target_version, str)
            or not self.target_version.strip()
            or len(self.target_version) > 64
            or any(ord(char) < 32 for char in self.target_version)
        ):
            raise ValueError("A bounded target version is required.")
        if self.target_source_kind not in {
            "official_release_api", "trusted_repository_release", "operator"
        }:
            raise ValueError("The target release provenance type is unsupported.")
        if not _valid_public_https_url(self.target_source_url):
            raise ValueError("The target release source must be a public HTTPS reference.")
        if not _aware(self.target_fetched_at) or not _aware(self.target_expires_at):
            raise ValueError("Target release timestamps must be timezone-aware.")
        if self.target_expires_at <= self.target_fetched_at:
            raise ValueError("Target release expiry must follow its fetch time.")
        if self.compatibility not in {"compatible", "incompatible", "unknown"}:
            raise ValueError("Compatibility status is invalid.")
        if not _valid_public_https_url(self.compatibility_source_url):
            raise ValueError("Compatibility provenance must be a public HTTPS reference.")
        if not _aware(self.compatibility_checked_at) or not _aware(self.preconditions_checked_at):
            raise ValueError("Compatibility and precondition timestamps must be timezone-aware.")
        for field_name in ("permissions_verified", "backup_capable",
                           "preservation_verified", "rollback_available"):
            if not isinstance(getattr(self, field_name), bool):
                raise ValueError(f"{field_name} must be boolean.")
        for field_name in ("required_disk_bytes", "available_disk_bytes",
                           "expected_downtime_seconds"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer.")
        if self.required_disk_bytes > 2**63 - 1 or self.available_disk_bytes > 2**63 - 1:
            raise ValueError("Disk-space values exceed the supported bound.")
        if self.expected_downtime_seconds > 7 * 24 * 60 * 60:
            raise ValueError("Expected downtime exceeds the supported bound.")
        if (
            not isinstance(self.preservation_scope, tuple)
            or not self.preservation_scope
            or len(self.preservation_scope) > 32
            or any(not isinstance(item, str) or not _SCOPE_RE.fullmatch(item)
                   for item in self.preservation_scope)
            or len(set(self.preservation_scope)) != len(self.preservation_scope)
        ):
            raise ValueError("An explicit, unique preservation scope is required.")
        if (
            not isinstance(self.rollback_method, str)
            or not self.rollback_method.strip()
            or len(self.rollback_method) > 240
            or any(ord(char) < 32 for char in self.rollback_method)
        ):
            raise ValueError("A bounded rollback method description is required.")


@dataclass(frozen=True, slots=True)
class UpdatePreflightResolution:
    """Read-only result; ready means customer review only, never execution."""

    status: PreflightStatus
    reason: str

    def __post_init__(self) -> None:
        if self.status not in {"ready_for_customer_review", "unknown", "blocked", "stale"}:
            raise ValueError("Preflight status is invalid.")
        if not isinstance(self.reason, str) or not self.reason or len(self.reason) > 240:
            raise ValueError("Preflight reason is invalid.")


def assess_update_preflight(
    strategy_resolution: StrategyResolution,
    evidence: UpdatePreflightEvidence,
    *,
    now: datetime | None = None,
    max_evidence_age: timedelta = timedelta(hours=24),
) -> UpdatePreflightResolution:
    """Check offer prerequisites without authorising or performing an update."""
    if not isinstance(strategy_resolution, StrategyResolution):
        raise TypeError("A typed update strategy resolution is required.")
    if not isinstance(evidence, UpdatePreflightEvidence):
        raise TypeError("Typed update preflight evidence is required.")
    if strategy_resolution.status != "matched" or strategy_resolution.strategy is None:
        return UpdatePreflightResolution(
            "unknown", "A single reviewed update strategy has not been resolved."
        )
    # StrategyResolution is a public data contract and can be constructed
    # directly; do not assume it necessarily came from the resolver.
    strategy = strategy_resolution.strategy
    if not isinstance(strategy, UpdateStrategy):
        return UpdatePreflightResolution(
            "blocked", "The selected strategy record is invalid."
        )
    if not (
        strategy.enabled
        and strategy.reviewed
        and strategy.preservation_verified
        and strategy.backup_verified
        and strategy.rollback_verified
    ):
        return UpdatePreflightResolution(
            "blocked", "The selected strategy has not passed every administrator safety gate."
        )

    current_time = now or datetime.now(UTC)
    if (
        not _aware(current_time)
        or not isinstance(max_evidence_age, timedelta)
        or max_evidence_age < timedelta(minutes=1)
        or max_evidence_age > timedelta(days=30)
    ):
        raise ValueError("The preflight freshness policy is invalid.")

    timestamps = (evidence.target_fetched_at, evidence.compatibility_checked_at,
                  evidence.preconditions_checked_at)
    if any(
        stamp > current_time + timedelta(minutes=5)
        or current_time - stamp > max_evidence_age
        for stamp in timestamps
    ) or evidence.target_expires_at <= current_time:
        return UpdatePreflightResolution(
            "stale", "Target release, compatibility or precondition evidence is stale or expired."
        )

    if evidence.compatibility == "unknown":
        return UpdatePreflightResolution(
            "unknown", "Compatibility has not been established by trusted evidence."
        )
    if evidence.compatibility == "incompatible":
        return UpdatePreflightResolution(
            "blocked", "The proposed target is reported as incompatible."
        )
    if not evidence.permissions_verified:
        return UpdatePreflightResolution(
            "blocked", "Required Game Panel permissions have not been verified."
        )
    if evidence.available_disk_bytes < evidence.required_disk_bytes:
        return UpdatePreflightResolution(
            "blocked", "Verified available disk space is below the required amount."
        )
    if not evidence.backup_capable:
        return UpdatePreflightResolution(
            "blocked", "A supported backup capability has not been verified."
        )
    if not evidence.preservation_verified:
        return UpdatePreflightResolution(
            "blocked", "The customer-data preservation scope has not been verified."
        )
    if not evidence.rollback_available or not strategy_resolution.strategy.rollback_verified:
        return UpdatePreflightResolution(
            "blocked", "A verified rollback path is not available."
        )

    return UpdatePreflightResolution(
        "ready_for_customer_review",
        "Preflight passed; present the proposed changes and request customer approval. No update or backup has been performed.",
    )
