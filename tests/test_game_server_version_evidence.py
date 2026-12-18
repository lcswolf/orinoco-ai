"""Tests that distinguish server-reported version hints from verified versions."""

from datetime import UTC, datetime

import pytest

from orinoco.game_servers.contracts import ServerStatus
from orinoco.game_servers.evidence import ServerEvidence, assess_workload
from orinoco.game_servers.live_status_evidence import (
    evidence_from_minecraft_bedrock_status,
    evidence_from_minecraft_java_status,
)
from orinoco.game_servers.version_evidence import extract_reported_game_version

NOW = datetime(2026, 12, 18, tzinfo=UTC)


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("1.21.4", "1.21.4"),
        ("Paper 1.21.4", "1.21.4"),
        ("Purpur 1.21.4-2416", "1.21.4-2416"),
        ("Bedrock Dedicated Server 1.21.80.01", "1.21.80.01"),
        ("Minecraft 26.1", "26.1"),
        ("untrusted-version", None),
        ("Paper 1.21.4 API 1.20.6", None),
        ("Paper 1.21.4<script>", None),
        ("1.21.4\nsecret", None),
        (None, None),
    ],
)
def test_only_one_safe_numeric_version_token_is_extracted(label, expected):
    assert extract_reported_game_version(label) == expected


def test_java_protocol_version_is_reported_but_not_promoted_to_verified_game_version():
    status = ServerStatus(
        adapter_id="minecraft_java_status",
        server_id="server123",
        state="online",
        checked_at=NOW,
        version="Paper 1.21.4",
    )
    facts = evidence_from_minecraft_java_status(
        status,
        expected_server_id="server123",
    )
    assessment = assess_workload((
        ServerEvidence("egg_name", "Paper", "pterodactyl_egg", NOW),
        *facts,
    ))

    assert assessment.status == "identified"
    assert assessment.reported_game_version == "1.21.4"
    assert assessment.game_version is None
    assert assessment.software_version is None


def test_bedrock_protocol_version_is_reported_as_unverified_not_server_package_version():
    status = ServerStatus(
        adapter_id="minecraft_bedrock_status",
        server_id="server123",
        state="online",
        checked_at=NOW,
        version="Bedrock Dedicated Server 1.21.80.01",
    )
    facts = evidence_from_minecraft_bedrock_status(
        status,
        expected_server_id="server123",
    )
    assessment = assess_workload((
        ServerEvidence("egg_name", "Minecraft Bedrock", "pterodactyl_egg", NOW),
        *facts,
    ))

    assert assessment.reported_game_version == "1.21.80.01"
    assert assessment.game_version is None


def test_conflicting_reported_versions_are_not_selected():
    assessment = assess_workload((
        ServerEvidence("reported_version", "1.21.4", "live_status", NOW),
        ServerEvidence("reported_version", "1.20.6", "live_status", NOW),
    ))
    assert assessment.reported_game_version is None


@pytest.mark.parametrize("value", ["", "x" * 65, "1.21.4\nsecret", 123])
def test_server_status_rejects_invalid_version_text(value):
    with pytest.raises(ValueError):
        ServerStatus(
            adapter_id="minecraft_java_status",
            server_id="server123",
            state="online",
            checked_at=NOW,
            version=value,
        )


def test_startup_log_parser_extracts_only_recognised_java_startup_lines():
    from orinoco.game_servers.version_evidence import parse_minecraft_java_startup_version

    assert parse_minecraft_java_startup_version(
        "[12:00:00 INFO]: Starting minecraft server version 1.21.4\n"
    ) == "1.21.4"
    assert parse_minecraft_java_startup_version(
        "[12:00:00 INFO]: Loading Minecraft 1.21.4 with Fabric Loader 0.16.10\n"
    ) == "1.21.4"
    assert parse_minecraft_java_startup_version(
        "Player chat: I am running version 1.20.6\n"
    ) is None
    assert parse_minecraft_java_startup_version(
        "Starting minecraft server version 1.21.4\n"
        "Starting minecraft server version 1.20.6\n"
    ) is None


def test_startup_log_version_is_low_confidence_and_conflicts_with_protocol_hint():
    from orinoco.game_servers.version_evidence import parse_minecraft_java_startup_version

    version = parse_minecraft_java_startup_version(
        "Loading Minecraft 1.21.4 with Fabric Loader 0.16.10"
    )
    assert version == "1.21.4"
    log_fact = ServerEvidence("reported_version", version, "server_log", NOW, 0.65)
    protocol_fact = ServerEvidence("reported_version", "1.20.6", "live_status", NOW, 0.55)
    assessment = assess_workload((log_fact, protocol_fact))
    assert assessment.reported_game_version is None


def test_startup_log_version_agrees_with_protocol_without_becoming_verified():
    from orinoco.game_servers.version_evidence import parse_minecraft_java_startup_version

    version = parse_minecraft_java_startup_version(
        "Starting minecraft server version 1.21.4"
    )
    assessment = assess_workload((
        ServerEvidence("reported_version", version, "server_log", NOW, 0.65),
        ServerEvidence("reported_version", version, "live_status", NOW, 0.55),
    ))
    assert assessment.reported_game_version == "1.21.4"
    assert assessment.game_version is None
