from datetime import datetime, timezone

import pytest

from orinoco.game_servers.contracts import ServerStatus
from orinoco.game_servers.workload_assessment import (
    assess_minecraft_bedrock_workload,
    assess_minecraft_java_workload,
)


NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
EGG = {"uuid": "12345678-1234-1234-1234-123456789abc", "name": "Minecraft Java"}


def _status(**overrides):
    values = {
        "adapter_id": "minecraft_java_status",
        "server_id": "server-123",
        "state": "online",
        "checked_at": NOW,
        "version": "Paper 1.21.4",
        "details": {"motd": "Minecraft Java", "release": "1.21.4"},
    }
    values.update(overrides)
    return ServerStatus(**values)


def test_composes_egg_and_approved_live_status_into_workload_assessment():
    assessment = assess_minecraft_java_workload(
        egg=EGG, status=_status(), expected_server_id="server-123", observed_at=NOW
    )
    assert assessment.status == "identified"
    assert assessment.workload == "minecraft_java"
    assert assessment.software is None
    assert assessment.game_version is None
    assert assessment.software_version is None
    assert {item.source for item in assessment.evidence} == {"pterodactyl_egg", "live_status"}


def test_egg_without_approved_live_status_remains_unknown():
    assessment = assess_minecraft_java_workload(
        egg=EGG, status=None, expected_server_id="server-123", observed_at=NOW
    )
    assert assessment.status == "unknown"
    assert assessment.workload == "unknown"
    assert assessment.software is None


def test_unmatched_live_status_cannot_corroborate_selected_server_egg():
    assessment = assess_minecraft_java_workload(
        egg=EGG, status=_status(server_id="another-server"),
        expected_server_id="server-123", observed_at=NOW
    )
    assert assessment.status == "unknown"
    assert assessment.workload == "unknown"


def test_offline_status_does_not_corroborate_egg():
    assessment = assess_minecraft_java_workload(
        egg=EGG, status=_status(state="offline"),
        expected_server_id="server-123", observed_at=NOW
    )
    assert assessment.status == "unknown"
    assert assessment.workload == "unknown"


def test_missing_egg_and_status_is_unknown_without_evidence():
    assessment = assess_minecraft_java_workload(
        egg=None, status=None, expected_server_id="server-123", observed_at=NOW
    )
    assert assessment.status == "unknown"
    assert assessment.evidence == ()


def test_non_status_object_is_rejected_when_supplied():
    with pytest.raises(TypeError, match="validated game-server status"):
        assess_minecraft_java_workload(
            egg=EGG, status={"state": "online"},
            expected_server_id="server-123", observed_at=NOW
        )


def test_bedrock_egg_without_approved_status_remains_unknown():
    result = assess_minecraft_bedrock_workload(
        egg={"uuid": "12345678-1234-1234-1234-123456789abc", "name": "Minecraft Bedrock"},
        status=None, expected_server_id="server-123", observed_at=NOW,
    )
    assert result.status == "unknown"
    assert result.workload == "unknown"
