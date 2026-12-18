"""Evidence-backed, read-only classification of Pterodactyl workloads.

This module is deliberately provider-neutral. It consumes already-sanitised
metadata facts; it does not call Panel APIs, inspect files, execute commands,
or perform server actions. Unknown and conflicting evidence stays unknown.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Literal

EvidenceKind = Literal[
    "egg_id",
    "egg_uuid",
    "egg_name",
    "docker_image",
    "live_protocol",
    "workload",
    "software",
    "game_version",
    "software_version",
    "reported_version",
]
EvidenceSource = Literal[
    "pterodactyl_egg",
    "pterodactyl_image",
    "live_status",
    "trusted_metadata",
    "server_log",
    "operator",
]

_ALLOWED_KINDS = frozenset({
    "egg_id", "egg_uuid", "egg_name", "docker_image", "live_protocol",
    "workload", "software", "game_version", "software_version", "reported_version",
})
_ALLOWED_SOURCES = frozenset({
    "pterodactyl_egg", "pterodactyl_image", "live_status",
    "trusted_metadata", "server_log", "operator",
})
_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_ -]{0,63}$")
_TOKEN_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True, slots=True)
class ServerEvidence:
    """One bounded fact with its origin and observation time.

    Values must already be allowlisted/sanitised by the provider adapter.
    Never place environment variables, credentials, file contents or console
    output in this structure.
    """

    kind: EvidenceKind
    value: str
    source: EvidenceSource
    observed_at: datetime
    confidence: float = 1.0

    def __post_init__(self) -> None:
        if self.kind not in _ALLOWED_KINDS:
            raise ValueError("Unsupported server evidence kind.")
        if self.source not in _ALLOWED_SOURCES:
            raise ValueError("Unsupported server evidence source.")
        if not isinstance(self.value, str) or not self.value.strip() or len(self.value) > 256:
            raise ValueError("Evidence values must be non-empty and at most 256 characters.")
        if any(ord(char) < 32 for char in self.value):
            raise ValueError("Evidence values must not contain control characters.")
        if not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None:
            raise ValueError("Evidence timestamps must be timezone-aware.")
        if (
            isinstance(self.confidence, bool)
            or not isinstance(self.confidence, (int, float))
            or not 0.0 <= self.confidence <= 1.0
        ):
            raise ValueError("Evidence confidence must be between 0 and 1.")


@dataclass(frozen=True, slots=True)
class WorkloadAssessment:
    """Conservative classification and separately typed version facts."""

    status: Literal["identified", "unknown", "ambiguous"]
    workload: str
    software: str | None
    game_version: str | None
    software_version: str | None
    confidence: float
    evidence: tuple[ServerEvidence, ...]

    @property
    def reported_game_version(self) -> str | None:
        """Return one server-reported version hint, never a verified installed version."""
        values = {
            item.value.strip()
            for item in self.evidence
            if item.kind == "reported_version"
        }
        return next(iter(values)) if len(values) == 1 else None

    def __post_init__(self) -> None:
        if self.status not in {"identified", "unknown", "ambiguous"}:
            raise ValueError("Invalid workload assessment status.")
        if (
            isinstance(self.confidence, bool)
            or not isinstance(self.confidence, (int, float))
            or not 0.0 <= self.confidence <= 1.0
        ):
            raise ValueError("Assessment confidence must be between 0 and 1.")
        if self.status != "identified" and (
            self.workload != "unknown" or self.software is not None
        ):
            raise ValueError("Unidentified assessments cannot claim a workload or software.")


# Explicit aliases only. Egg names/images are hints, not proof of update safety.
_GAME_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("minecraft_java", ("minecraft java", "minecraft-java", "java minecraft")),
    ("minecraft_bedrock", ("minecraft bedrock", "minecraft-bedrock", "bedrock minecraft")),
    ("rust", ("rust", "rust dedicated", "rust server")),
    ("valheim", ("valheim",)),
    ("terraria", ("terraria",)),
    ("factorio", ("factorio",)),
    ("palworld", ("palworld",)),
)
def _normalise(value: str) -> str:
    return _TOKEN_RE.sub(" ", value.casefold()).strip()


def _matches_alias(value: str, alias: str) -> bool:
    normal = _normalise(value)
    needle = _normalise(alias)
    return bool(needle) and f" {needle} " in f" {normal} "


def _unique_fact(
    facts: tuple[ServerEvidence, ...], kind: str
) -> tuple[str | None, bool]:
    values = {
        item.value.strip()
        for item in facts
        if item.kind == kind
    }
    if len(values) > 1:
        return None, True
    return (next(iter(values)) if values else None), False


def _version_fact(facts: tuple[ServerEvidence, ...], kind: str) -> tuple[str | None, bool]:
    value, conflict = _unique_fact(facts, kind)
    if conflict or value is None:
        return None, conflict
    if not _VERSION_RE.fullmatch(value):
        return None, True
    return value, False


def _games_for_identity_label(value: str) -> set[str]:
    """Return candidate game labels; live protocol evidence must still corroborate them."""
    normal = _normalise(value)
    tokens = set(normal.split())
    if "bedrock" in tokens:
        return {"minecraft_bedrock"}
    if "minecraft" in tokens or tokens.intersection({
        "paper", "papermc", "purpur", "fabric", "forge", "vanilla", "spigot", "folia"
    }):
        return {"minecraft_java"}
    detected: set[str] = set()
    for game, aliases in _GAME_ALIASES:
        if game.startswith("minecraft_"):
            continue
        if any(_matches_alias(value, alias) for alias in aliases):
            detected.add(game)
    return detected


def candidate_game_from_egg_name(egg_name: object) -> str | None:
    """Select a protocol adapter candidate from a known Egg label, never prove identity."""
    if not isinstance(egg_name, str) or not egg_name.strip() or len(egg_name) > 120:
        return None
    candidates = _games_for_identity_label(egg_name)
    return next(iter(candidates)) if len(candidates) == 1 else None


def assess_workload(evidence: Iterable[ServerEvidence]) -> WorkloadAssessment:
    """Classify only when evidence is consistent; never infer a version.

    Two independent metadata sources can corroborate a game identity. A single
    explicit workload/software fact from an operator or trusted metadata source
    is accepted as a declared identity, but still carries its supplied
    confidence. Egg display names alone are insufficient to identify a game.
    """
    facts = tuple(evidence)
    if len(facts) > 64:
        raise ValueError("At most 64 evidence facts may be assessed.")
    if any(not isinstance(item, ServerEvidence) for item in facts):
        raise TypeError("All evidence items must be ServerEvidence instances.")

    game_version, game_conflict = _version_fact(facts, "game_version")
    software_version, software_conflict = _version_fact(facts, "software_version")
    if game_conflict or software_conflict:
        game_version = None if game_conflict else game_version
        software_version = None if software_conflict else software_version

    explicit_workload, workload_conflict = _unique_fact(facts, "workload")
    explicit_software, software_conflict = _unique_fact(facts, "software")
    if workload_conflict or software_conflict:
        return WorkloadAssessment(
            "ambiguous", "unknown", None, game_version, software_version, 0.0, facts
        )

    identity_facts = tuple(item for item in facts if item.kind in {
        "egg_name", "docker_image", "live_protocol"
    })
    detected_games: set[str] = set()
    for item in identity_facts:
        detected_games.update(_games_for_identity_label(item.value))

    declared_workload = (
        _normalise(explicit_workload).replace(" ", "_")
        if explicit_workload else None
    )
    if declared_workload:
        if declared_workload not in {"game_server", "application", "bot", "unknown"}:
            return WorkloadAssessment(
                "ambiguous", "unknown", None, game_version, software_version, 0.0, facts
            )
        if declared_workload == "unknown":
            return WorkloadAssessment(
                "unknown", "unknown", None, game_version, software_version, 0.0, facts
            )
        if declared_workload != "game_server":
            return WorkloadAssessment(
                "identified", declared_workload, None, game_version, software_version,
                min(item.confidence for item in facts if item.kind == "workload"), facts
            )

    if len(detected_games) > 1:
        return WorkloadAssessment(
            "ambiguous", "unknown", None, game_version, software_version, 0.0, facts
        )

    if declared_workload == "game_server" and not detected_games:
        return WorkloadAssessment(
            "unknown", "unknown", None, game_version, software_version, 0.0, facts
        )

    if len(detected_games) == 1:
        game = next(iter(detected_games))
        corroborating = {
            item.source for item in identity_facts
            if game in _games_for_identity_label(item.value)
        }
        # A single Egg/image label may be suggestive, but does not establish
        # the actual workload. Require two distinct metadata/live evidence sources.
        if len(corroborating) < 2:
            return WorkloadAssessment(
                "unknown", "unknown", None, game_version, software_version, 0.0, facts
            )

        # Egg names and container image labels are hints, not proof of the
        # software actually running. Only an explicit trusted software fact
        # may populate this field.
        software = explicit_software.strip().casefold() if explicit_software else None

        confidence = min(
            0.99,
            sum(item.confidence for item in identity_facts
                if item.source in {"pterodactyl_egg", "pterodactyl_image", "live_status"})
            / max(2, len(corroborating)),
        )
        return WorkloadAssessment(
            "identified", game, software, game_version, software_version,
            confidence, facts
        )

    # Do not turn an unrecognised Egg or arbitrary image into a guessed workload.
    return WorkloadAssessment(
        "unknown", "unknown", None, game_version, software_version, 0.0, facts
    )
