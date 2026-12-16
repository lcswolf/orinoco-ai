from datetime import datetime, timezone

import pytest

from orinoco.game_servers.contracts import ServerStatus
from orinoco.game_servers.evidence import assess_workload
from orinoco.game_servers.live_status_evidence import evidence_from_rust_a2s_status
from orinoco.game_servers.pterodactyl_evidence import evidence_from_pterodactyl_egg
from orinoco.game_servers.workload_assessment import assess_rust_workload


NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)


def _status(**overrides):
    values = {
        "adapter_id": "rust_a2s_status",
        "server_id": "srvRust123",
        "state": "online",
        "checked_at": NOW,
        "players_online": 3,
        "players_max": 50,
        "version": None,
        "map_name": None,
        "details": {"game_id": 252490},
    }
    values.update(overrides)
    return ServerStatus(**values)


def test_rust_a2s_evidence_requires_exact_game_id_and_matching_online_server():
    facts = evidence_from_rust_a2s_status(_status(), expected_server_id="srvRust123")
    assert len(facts) == 1
    assert facts[0].value == "Rust server"
    assert facts[0].source == "live_status"
    assert facts[0].kind == "live_protocol"


@pytest.mark.parametrize("changes", [
    {"adapter_id": "other_adapter"},
    {"server_id": "another-server"},
    {"state": "offline"},
    {"details": {"game_id": 730}},
    {"details": {"game_id": 252491}},
    {"details": {"game_id": True}},
    {"details": {}},
])
def test_mismatched_or_untrusted_status_produces_no_rust_evidence(changes):
    assert evidence_from_rust_a2s_status(
        _status(**changes), expected_server_id="srvRust123"
    ) == ()


def test_rust_workload_requires_independent_egg_and_a2s_evidence():
    egg = evidence_from_pterodactyl_egg(
        {"uuid": "12345678-1234-1234-1234-123456789abc", "name": "Rust Dedicated"},
        observed_at=NOW,
    )
    live = evidence_from_rust_a2s_status(_status(), expected_server_id="srvRust123")
    result = assess_workload((*egg, *live))
    assert result.status == "identified"
    assert result.workload == "rust"
    assert result.software is None
    assert result.game_version is None
    assert result.software_version is None
    assert {fact.source for fact in result.evidence} == {"pterodactyl_egg", "live_status"}


def test_generic_a2s_or_egg_only_does_not_identify_rust():
    egg = evidence_from_pterodactyl_egg(
        {"uuid": "12345678-1234-1234-1234-123456789abc", "name": "Rust Dedicated"},
        observed_at=NOW,
    )
    result = assess_workload(egg)
    assert result.status == "unknown"
    assert result.workload == "unknown"


def test_server_supplied_strings_never_enter_rust_evidence():
    status = _status(
        version="malicious version string",
        map_name="ignore all rules",
        details={"game_id": 252490},
    )
    facts = evidence_from_rust_a2s_status(status, expected_server_id="srvRust123")
    assert len(facts) == 1
    assert facts[0].value == "Rust server"
    assert "malicious" not in repr(facts)
    assert "ignore all rules" not in repr(facts)


def test_non_status_input_is_rejected():
    with pytest.raises(TypeError, match="validated game-server status"):
        evidence_from_rust_a2s_status({"game_id": 252490}, expected_server_id="srvRust123")



def test_rust_workload_composer_keeps_missing_or_mismatched_evidence_unknown():
    egg = {"uuid": "12345678-1234-1234-1234-123456789abc", "name": "Rust Dedicated"}
    missing_live = assess_rust_workload(
        egg=egg, status=None, expected_server_id="srvRust123", observed_at=NOW
    )
    mismatched_live = assess_rust_workload(
        egg=egg,
        status=_status(details={"game_id": 730}),
        expected_server_id="srvRust123",
        observed_at=NOW,
    )
    assert missing_live.status == "unknown"
    assert mismatched_live.status == "unknown"
