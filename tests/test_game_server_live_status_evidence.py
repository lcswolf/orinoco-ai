from datetime import datetime, timezone

import pytest

from orinoco.game_servers.contracts import ServerStatus
from orinoco.game_servers.evidence import assess_workload
from orinoco.game_servers.live_status_evidence import (
    evidence_from_minecraft_bedrock_status,
    evidence_from_minecraft_java_status,
)
from orinoco.game_servers.pterodactyl_evidence import evidence_from_pterodactyl_egg


def _status(**overrides):
    values = {
        "adapter_id": "minecraft_java_status",
        "server_id": "server-123",
        "state": "online",
        "checked_at": datetime(2026, 12, 15, tzinfo=timezone.utc),
        "players_online": 3,
        "players_max": 20,
        "version": "Paper 1.21.4",
        "details": {"motd": "Minecraft Java"},
    }
    values.update(overrides)
    return ServerStatus(**values)


def test_live_java_status_corroborates_egg_without_importing_server_text():
    egg = evidence_from_pterodactyl_egg(
        {
            "uuid": "12345678-1234-1234-1234-123456789abc",
            "name": "Minecraft Java",
            "extra": "ignored",
        },
        observed_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
    )
    live = evidence_from_minecraft_java_status(
        _status(),
        expected_server_id="server-123",
    )

    assert len(live) == 2
    assert live[0].kind == "live_protocol"
    assert live[0].value == "Minecraft Java"
    assert live[0].source == "live_status"
    assert live[1].kind == "reported_version"
    assert live[1].value == "1.21.4"
    assert live[1].confidence == 0.55
    assessment = assess_workload((*egg, *live))
    assert assessment.status == "identified"
    assert assessment.workload == "minecraft_java"
    assert assessment.software is None
    assert assessment.game_version is None
    assert assessment.software_version is None


@pytest.mark.parametrize(
    "overrides,expected_server_id",
    [
        ({"adapter_id": "other_adapter"}, "server-123"),
        ({"server_id": "another-server"}, "server-123"),
        ({"state": "offline"}, "server-123"),
        ({"state": "unknown"}, "server-123"),
    ],
)
def test_unmatched_or_unsuccessful_status_produces_no_evidence(overrides, expected_server_id):
    assert evidence_from_minecraft_java_status(
        _status(**overrides),
        expected_server_id=expected_server_id,
    ) == ()


def test_non_status_input_is_rejected():
    with pytest.raises(TypeError):
        evidence_from_minecraft_java_status(
            {"adapter_id": "minecraft_java_status"},
            expected_server_id="server-123",
        )


def test_bedrock_status_requires_matching_online_protocol_and_marks_version_unverified():
    status = _status(adapter_id="minecraft_bedrock_status", version="Bedrock 1.21.80.01")
    facts = evidence_from_pterodactyl_egg(
        {"uuid": "12345678-1234-1234-1234-123456789abc", "name": "Minecraft Bedrock"},
        observed_at=status.checked_at,
    )
    live = evidence_from_minecraft_bedrock_status(status, expected_server_id="server-123")
    result = assess_workload((*facts, *live))
    assert result.status == "identified"
    assert result.workload == "minecraft_bedrock"
    assert result.game_version is None
    assert result.software_version is None
    assert result.reported_game_version == "1.21.80.01"


@pytest.mark.parametrize("changes", [
    {"adapter_id": "minecraft_java_status"},
    {"server_id": "different-server"},
    {"state": "offline"},
])
def test_bedrock_status_mismatch_or_offline_produces_no_evidence(changes):
    values = {"adapter_id": "minecraft_bedrock_status", **changes}
    assert evidence_from_minecraft_bedrock_status(
        _status(**values),
        expected_server_id="server-123",
    ) == ()
