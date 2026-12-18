"""Fail-closed, read-only selection of reviewed game-server update strategies.

This module describes which update path could be offered; it never executes an
update, calls a provider, reads customer files, or treats server-reported
version hints as verified installed versions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import islice
from typing import Iterable, Literal
from urllib.parse import urlsplit

from orinoco.game_servers.evidence import WorkloadAssessment

StrategyKind = Literal[
    "egg_reinstall",
    "manual_file_replacement",
    "version_pinned_installer",
    "in_place_updater",
]
_INSTALL_METHOD_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
_EGG_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


@dataclass(frozen=True, slots=True)
class UpdateStrategy:
    """An administrator-reviewed description of one exact installation path.

    Boolean verification gates are deliberately explicit. Merely registering
    a strategy, identifying a game, or matching an Egg does not make it usable.
    """

    strategy_id: str
    workload: str
    software: str
    installation_method: str
    kind: StrategyKind
    source_url: str
    egg_uuid: str | None = None
    requires_software_version: bool = False
    enabled: bool = False
    reviewed: bool = False
    preservation_verified: bool = False
    backup_verified: bool = False
    rollback_verified: bool = False
    minimum_confidence: float = 0.8

    def __post_init__(self) -> None:
        if not isinstance(self.strategy_id, str) or not _IDENTIFIER_RE.fullmatch(self.strategy_id):
            raise ValueError("Update strategy ID is invalid.")
        for field_name, value in (("workload", self.workload), ("software", self.software)):
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 64
                or any(ord(char) < 32 for char in value)
            ):
                raise ValueError(f"Update strategy {field_name} is invalid.")
        if (
            not isinstance(self.installation_method, str)
            or not _INSTALL_METHOD_RE.fullmatch(self.installation_method)
        ):
            raise ValueError("Update strategy installation method is invalid.")
        if not isinstance(self.kind, str) or self.kind not in {
            "egg_reinstall",
            "manual_file_replacement",
            "version_pinned_installer",
            "in_place_updater",
        }:
            raise ValueError("Update strategy kind is unsupported.")
        parsed = urlsplit(self.source_url) if isinstance(self.source_url, str) else None
        if (
            parsed is None
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Update strategy source must be a public HTTPS URL without credentials.")
        if self.egg_uuid is not None and (
            not isinstance(self.egg_uuid, str) or not _EGG_UUID_RE.fullmatch(self.egg_uuid)
        ):
            raise ValueError("Update strategy Egg UUID is invalid.")
        if self.kind == "egg_reinstall" and (
            self.installation_method != "pterodactyl_egg" or self.egg_uuid is None
        ):
            raise ValueError("Egg reinstall strategies require the exact Pterodactyl Egg installation method and UUID.")
        for field_name in (
            "requires_software_version",
            "enabled",
            "reviewed",
            "preservation_verified",
            "backup_verified",
            "rollback_verified",
        ):
            if not isinstance(getattr(self, field_name), bool):
                raise ValueError(f"Update strategy {field_name} must be boolean.")
        if (
            isinstance(self.minimum_confidence, bool)
            or not isinstance(self.minimum_confidence, (int, float))
            or not 0.0 <= self.minimum_confidence <= 1.0
        ):
            raise ValueError("Update strategy confidence threshold is invalid.")


@dataclass(frozen=True, slots=True)
class StrategyResolution:
    """A safe explanation of whether a reviewed strategy can be offered."""

    status: Literal["matched", "unknown", "unverified", "unsupported", "ambiguous"]
    strategy: UpdateStrategy | None
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.status, str) or self.status not in {"matched", "unknown", "unverified", "unsupported", "ambiguous"}:
            raise ValueError("Strategy resolution status is invalid.")
        if (self.status == "matched") != (self.strategy is not None):
            raise ValueError("Only a matched resolution may contain a strategy.")
        if not isinstance(self.reason, str) or not self.reason or len(self.reason) > 240:
            raise ValueError("Strategy resolution reason is invalid.")


def resolve_update_strategy(
    assessment: WorkloadAssessment,
    *,
    installation_method: str,
    strategies: Iterable[UpdateStrategy],
    egg_uuid: str | None = None,
    now: datetime | None = None,
    max_evidence_age: timedelta = timedelta(hours=24),
) -> StrategyResolution:
    """Resolve one exact, reviewed strategy without performing any action.

    A workload must be identified with a verified game version. A live protocol
    or startup-log reported_version hint is insufficient. The installation
    method must be independently established by the caller; it is never
    inferred from a game name, Egg label or Docker image.
    """
    if not isinstance(assessment, WorkloadAssessment):
        raise TypeError("A verified workload assessment is required.")
    if assessment.status != "identified" or assessment.workload == "unknown":
        return StrategyResolution("unknown", None, "The installed workload is not identified confidently.")
    if not assessment.software:
        return StrategyResolution("unknown", None, "The server software has not been verified.")
    if not assessment.game_version:
        return StrategyResolution("unverified", None, "The installed game version is not verified.")
    current_time = now or datetime.now(UTC)
    if (
        not isinstance(current_time, datetime)
        or current_time.tzinfo is None
        or current_time.utcoffset() is None
        or not isinstance(max_evidence_age, timedelta)
        or max_evidence_age < timedelta(minutes=1)
        or max_evidence_age > timedelta(days=30)
    ):
        raise ValueError("The evidence freshness policy is invalid.")
    relevant_facts = tuple(
        fact for fact in assessment.evidence
        if fact.kind in {
            "workload", "egg_uuid", "egg_name", "docker_image",
            "live_protocol", "software", "game_version", "software_version",
        }
    )
    if not relevant_facts or any(
        fact.observed_at > current_time + timedelta(minutes=5)
        or current_time - fact.observed_at > max_evidence_age
        for fact in relevant_facts
    ):
        return StrategyResolution("unverified", None, "The workload or version evidence is stale or future-dated.")
    verified_game_versions = {
        fact.value.strip()
        for fact in assessment.evidence
        if fact.kind == "game_version" and fact.source in {"trusted_metadata", "operator"}
    }
    if assessment.game_version not in verified_game_versions:
        return StrategyResolution("unverified", None, "The installed game version lacks an approved evidence source.")
    if (
        not isinstance(installation_method, str)
        or not _INSTALL_METHOD_RE.fullmatch(installation_method)
    ):
        return StrategyResolution("unknown", None, "The installation method is not verified.")
    if egg_uuid is not None and (
        not isinstance(egg_uuid, str) or not _EGG_UUID_RE.fullmatch(egg_uuid)
    ):
        return StrategyResolution("unknown", None, "The selected setup profile identity is invalid.")
    if installation_method == "pterodactyl_egg":
        authenticated_egg_ids = {
            fact.value.casefold()
            for fact in assessment.evidence
            if fact.kind == "egg_uuid" and fact.source == "pterodactyl_egg"
        }
        if (
            egg_uuid is None
            or len(authenticated_egg_ids) != 1
            or egg_uuid.casefold() not in authenticated_egg_ids
        ):
            return StrategyResolution(
                "unverified",
                None,
                "The selected setup profile is not corroborated by the authenticated Game Panel evidence.",
            )

    items = tuple(islice(strategies, 257))
    if len(items) > 256 or any(not isinstance(item, UpdateStrategy) for item in items):
        raise ValueError("The update strategy registry is invalid or too large.")

    candidates = [
        item for item in items
        if item.workload.casefold() == assessment.workload.casefold()
        and item.software.casefold() == assessment.software.casefold()
        and item.installation_method == installation_method
        and (item.egg_uuid is None or (
            egg_uuid is not None and item.egg_uuid.casefold() == egg_uuid.casefold()
        ))
    ]
    if not candidates:
        return StrategyResolution("unsupported", None, "No strategy matches this exact software and installation method.")
    if len(candidates) != 1:
        return StrategyResolution("ambiguous", None, "More than one strategy matches; administrator review is required.")

    strategy = candidates[0]
    if assessment.confidence < strategy.minimum_confidence:
        return StrategyResolution("unverified", None, "The workload evidence is below this strategy's confidence threshold.")
    if strategy.requires_software_version:
        verified_software_versions = {
            fact.value.strip()
            for fact in assessment.evidence
            if fact.kind == "software_version" and fact.source in {"trusted_metadata", "operator"}
        }
        if (
            not assessment.software_version
            or assessment.software_version not in verified_software_versions
        ):
            return StrategyResolution("unverified", None, "The installed server-software build is not verified by an approved source.")
    if not (
        strategy.enabled
        and strategy.reviewed
        and strategy.preservation_verified
        and strategy.backup_verified
        and strategy.rollback_verified
    ):
        return StrategyResolution("unverified", None, "The strategy has not passed every administrator review and safety gate.")
    return StrategyResolution("matched", strategy, "A reviewed strategy matches the verified installation.")
