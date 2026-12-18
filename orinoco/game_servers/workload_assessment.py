"""Compose trusted Pterodactyl and live-protocol facts into one assessment.

This pure orchestration boundary accepts sanitised Egg metadata and an optional
status result from the approved adapter. It performs no external operations.
"""
from __future__ import annotations

from datetime import datetime

from orinoco.game_servers.contracts import ServerStatus
from orinoco.game_servers.evidence import WorkloadAssessment, assess_workload
from orinoco.game_servers.live_status_evidence import (
    evidence_from_minecraft_bedrock_status,
    evidence_from_minecraft_java_status,
    evidence_from_rust_a2s_status,
)
from orinoco.game_servers.pterodactyl_evidence import evidence_from_pterodactyl_egg


def assess_minecraft_java_workload(
    *,
    egg: object,
    status: ServerStatus | None,
    expected_server_id: str,
    observed_at: datetime,
) -> WorkloadAssessment:
    """Assess Minecraft Java only when independent Egg and protocol facts agree.

    Egg must be the allowlisted mapping from the selected customer Client API.
    Status must come from MinecraftJavaAdapter after its trusted resolver has
    rechecked ownership and operator endpoint approval. Missing status is normal
    when no approved endpoint exists; it contributes no live evidence.

    A numeric version token may be retained separately as server-reported
    evidence. It is not trusted installed-version evidence and cannot select
    an update target.
    """
    facts = list(evidence_from_pterodactyl_egg(egg, observed_at=observed_at))
    if status is not None:
        facts.extend(
            evidence_from_minecraft_java_status(
                status,
                expected_server_id=expected_server_id,
            )
        )
    return assess_workload(facts)


def assess_minecraft_bedrock_workload(*, egg: object, status: ServerStatus | None,
                                      expected_server_id: str, observed_at: datetime) -> WorkloadAssessment:
    """Require independent Egg and approved Bedrock protocol evidence."""
    facts = list(evidence_from_pterodactyl_egg(egg, observed_at=observed_at))
    if status is not None:
        facts.extend(evidence_from_minecraft_bedrock_status(
            status, expected_server_id=expected_server_id
        ))
    return assess_workload(facts)



def assess_rust_workload(*, egg: object, status: ServerStatus | None,
                         expected_server_id: str, observed_at: datetime) -> WorkloadAssessment:
    """Require independent Pterodactyl Egg and Rust A2S GameID evidence."""
    facts = list(evidence_from_pterodactyl_egg(egg, observed_at=observed_at))
    if status is not None:
        facts.extend(evidence_from_rust_a2s_status(
            status, expected_server_id=expected_server_id
        ))
    return assess_workload(facts)
