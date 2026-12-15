from datetime import datetime, timezone

import pytest

from orinoco.game_servers.contracts import ServerStatus
from orinoco.game_servers.evidence import assess_workload
from orinoco.game_servers.live_status_evidence import evidence_from_minecraft_java_status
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

    assert len(live) == 1
    assert live[0].kind == "live_protocol"
    assert live[0].value == "Minecraft Java"
    assert live[0].source == "live_status"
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
