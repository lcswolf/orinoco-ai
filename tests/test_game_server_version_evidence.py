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
