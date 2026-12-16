"""Tests for conservative read-only workload evidence assessment."""
from datetime import datetime, timezone

import pytest

from orinoco.game_servers.evidence import (
    ServerEvidence,
    assess_workload,
    candidate_game_from_egg_name,
)


NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def fact(kind, value, source="pterodactyl_egg", confidence=1.0):
    return ServerEvidence(kind, value, source, NOW, confidence)


@pytest.mark.parametrize(
    ("egg_name", "expected"),
    [
        ("Paper", "minecraft_java"),
        ("Purpur", "minecraft_java"),
        ("Fabric", "minecraft_java"),
        ("Vanilla", "minecraft_java"),
        ("Minecraft", "minecraft_java"),
        ("Minecraft Bedrock", "minecraft_bedrock"),
        ("Bedrock", "minecraft_bedrock"),
        ("Rust", "rust"),
        ("Valheim", "valheim"),
        ("Some custom application", None),
    ],
)
def test_common_pterodactyl_egg_names_only_select_candidate_adapters(egg_name, expected):
    assert candidate_game_from_egg_name(egg_name) == expected


def test_paper_egg_requires_live_java_protocol_and_does_not_claim_software():
    result = assess_workload([
        fact("egg_name", "Paper"),
        fact("live_protocol", "Minecraft Java", "live_status"),
    ])
    assert result.status == "identified"
    assert result.workload == "minecraft_java"
    assert result.software is None


def test_identifies_minecraft_java_but_requires_explicit_software_evidence():
    result = assess_workload([
        fact("egg_name", "Paper Minecraft Java"),
        fact("docker_image", "ghcr.io/example/minecraft-java", "pterodactyl_image"),
        fact("live_protocol", "minecraft_java", "live_status"),
        fact("game_version", "1.21.4", "live_status"),
        fact("software", "Paper", "trusted_metadata"),
        fact("software_version", "build-123", "trusted_metadata"),
    ])

    assert result.status == "identified"
    assert result.workload == "minecraft_java"
    assert result.software == "paper"
    assert result.game_version == "1.21.4"
    assert result.software_version == "build-123"
    assert 0 < result.confidence <= 0.99


def test_egg_and_image_labels_do_not_verify_server_software():
    result = assess_workload([
        fact("egg_name", "Paper Minecraft Java"),
        fact("docker_image", "ghcr.io/example/minecraft-java", "pterodactyl_image"),
        fact("live_protocol", "minecraft_java", "live_status"),
    ])

    assert result.status == "identified"
    assert result.workload == "minecraft_java"
    assert result.software is None


def test_single_egg_name_is_not_enough_to_identify_workload():
    result = assess_workload([fact("egg_name", "Minecraft Java")])

    assert result.status == "unknown"
    assert result.workload == "unknown"
    assert result.software is None


def test_conflicting_game_signals_are_ambiguous():
    result = assess_workload([
        fact("egg_name", "Minecraft Java"),
        fact("docker_image", "minecraft-bedrock", "pterodactyl_image"),
    ])

    assert result.status == "ambiguous"
    assert result.workload == "unknown"


def test_bedrock_is_identified_only_with_two_independent_sources():
    result = assess_workload([
        fact("egg_name", "Minecraft Bedrock"),
        fact("live_protocol", "minecraft_bedrock", "live_status"),
    ])

    assert result.status == "identified"
    assert result.workload == "minecraft_bedrock"


def test_known_non_game_application_is_not_labelled_as_a_game_server():
    result = assess_workload([
        fact("workload", "application", "operator"),
        fact("egg_name", "Custom Node Application"),
    ])

    assert result.status == "identified"
    assert result.workload == "application"
    assert result.software is None


def test_unknown_egg_and_image_are_not_guessed():
    result = assess_workload([
        fact("egg_name", "Custom Dedicated Service"),
        fact("docker_image", "registry.example.invalid/custom:latest", "pterodactyl_image"),
    ])

    assert result.status == "unknown"
    assert result.workload == "unknown"


def test_conflicting_version_facts_are_not_arbitrarily_selected():
    result = assess_workload([
        fact("egg_name", "Minecraft Java"),
        fact("docker_image", "minecraft-java", "pterodactyl_image"),
        fact("game_version", "1.21.4", "live_status"),
        fact("game_version", "1.20.6", "trusted_metadata"),
    ])

    assert result.status == "identified"
    assert result.game_version is None


@pytest.mark.parametrize(
    ("kind", "value", "source"),
    [
        ("password", "secret", "operator"),
        ("egg_name", "contains\ncontrol", "pterodactyl_egg"),
        ("egg_name", "name", "untrusted"),
        ("egg_name", "x" * 257, "pterodactyl_egg"),
    ],
)
def test_rejects_unsupported_or_unbounded_evidence(kind, value, source):
    with pytest.raises(ValueError):
        fact(kind, value, source)


def test_rejects_naive_timestamps_and_invalid_confidence():
    with pytest.raises(ValueError, match="timezone-aware"):
        ServerEvidence("egg_name", "Minecraft Java", "pterodactyl_egg", datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="confidence"):
        fact("egg_name", "Minecraft Java", confidence=1.5)


def test_rejects_excessive_evidence_and_non_evidence_values():
    with pytest.raises(ValueError, match="At most 64"):
        assess_workload([fact("egg_id", str(i)) for i in range(65)])
    with pytest.raises(TypeError):
        assess_workload(["Minecraft Java"])



def test_explicit_unknown_workload_remains_unknown():
    result = assess_workload([fact("workload", "unknown", "operator")])
    assert result.status == "unknown"
    assert result.workload == "unknown"


def test_assessment_rejects_boolean_confidence():
    from orinoco.game_servers.evidence import WorkloadAssessment

    with pytest.raises(ValueError, match="confidence"):
        WorkloadAssessment("identified", "application", None, None, None, True, ())
