"""Derive minimal workload evidence from an authorised live status result.

Only the fact that a successful Minecraft Java status protocol exchange took
place is recorded. Server-controlled description, version text, player names,
and arbitrary detail fields are deliberately ignored.
"""
from __future__ import annotations

from orinoco.game_servers.contracts import ServerStatus
from orinoco.game_servers.evidence import ServerEvidence
from orinoco.game_servers.version_evidence import extract_reported_game_version


def evidence_from_minecraft_java_status(
    status: object,
    *,
    expected_server_id: str,
) -> tuple[ServerEvidence, ...]:
    """Return protocol evidence only for a matching successful status result.

    The caller must obtain status from the customer-scoped MinecraftJavaAdapter
    after its trusted resolver has rechecked ownership and endpoint approval.
    This helper never performs network or Panel access.
    """
    if not isinstance(status, ServerStatus):
        raise TypeError("A validated game-server status result is required.")
    if (
        not isinstance(expected_server_id, str)
        or not expected_server_id.strip()
        or len(expected_server_id) > 128
        or not isinstance(status.state, str)
        or status.adapter_id != "minecraft_java_status"
        or status.server_id != expected_server_id
        or status.state.casefold().strip() != "online"
    ):
        return ()

    facts = [
        ServerEvidence(
            kind="live_protocol",
            value="Minecraft Java",
            source="live_status",
            observed_at=status.checked_at,
            confidence=0.99,
        ),
    ]
    reported_version = extract_reported_game_version(status.version)
    if reported_version:
        facts.append(ServerEvidence(
            kind="reported_version",
            value=reported_version,
            source="live_status",
            observed_at=status.checked_at,
            confidence=0.55,
        ))
    return tuple(facts)


def evidence_from_minecraft_bedrock_status(status: object, *, expected_server_id: str) -> tuple[ServerEvidence, ...]:
    """Accept only a matching successful Bedrock protocol status."""
    if not isinstance(status, ServerStatus):
        raise TypeError("A validated game-server status result is required.")
    if (
        not isinstance(expected_server_id, str) or not expected_server_id.strip()
        or len(expected_server_id) > 128
        or not isinstance(status.state, str)
        or status.adapter_id != "minecraft_bedrock_status"
        or status.server_id != expected_server_id
        or status.state.casefold().strip() != "online"
    ):
        return ()
    facts = [ServerEvidence(
        kind="live_protocol", value="Minecraft Bedrock", source="live_status",
        observed_at=status.checked_at, confidence=0.99,
    )]
    reported_version = extract_reported_game_version(status.version)
    if reported_version:
        facts.append(ServerEvidence(
            kind="reported_version",
            value=reported_version,
            source="live_status",
            observed_at=status.checked_at,
            confidence=0.55,
        ))
    return tuple(facts)


def evidence_from_rust_a2s_status(status: object, *, expected_server_id: str) -> tuple[ServerEvidence, ...]:
    """Accept Rust evidence only from matching online A2S status with Rust GameID.

    A2S server names, descriptions, maps, keywords, version strings and player
    metadata are intentionally ignored. The numeric GameID is the sole
    protocol-specific discriminator at this boundary.
    """
    if not isinstance(status, ServerStatus):
        raise TypeError("A validated game-server status result is required.")
    if (
        not isinstance(expected_server_id, str)
        or not expected_server_id.strip()
        or len(expected_server_id) > 128
        or not isinstance(status.state, str)
        or status.adapter_id != "rust_a2s_status"
        or status.server_id != expected_server_id
        or status.state.casefold().strip() != "online"
    ):
        return ()
    game_id = status.details.get("game_id")
    if not isinstance(game_id, int) or isinstance(game_id, bool) or game_id != 252490:
        return ()
    return (
        ServerEvidence(
            kind="live_protocol",
            value="Rust server",
            source="live_status",
            observed_at=status.checked_at,
            confidence=0.99,
        ),
    )
