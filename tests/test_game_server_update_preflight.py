"""Tests for read-only game-server update preflight."""
from datetime import UTC, datetime, timedelta

import pytest

from orinoco.game_servers.evidence import ServerEvidence, assess_workload
from orinoco.game_servers.update_preflight import (
    UpdatePreflightEvidence,
    assess_update_preflight,
)
from orinoco.game_servers.update_strategy import (
    StrategyResolution,
    UpdateStrategy,
    resolve_update_strategy,
)

NOW = datetime(2026, 12, 18, tzinfo=UTC)
EGG = "12345678-1234-1234-1234-123456789abc"


def _strategy_resolution():
    facts = (
        ServerEvidence("egg_name", "Minecraft Java Paper", "pterodactyl_egg", NOW),
        ServerEvidence("egg_uuid", EGG, "pterodactyl_egg", NOW),
        ServerEvidence("live_protocol", "Minecraft Java", "live_status", NOW),
        ServerEvidence("software", "Paper", "trusted_metadata", NOW),
        ServerEvidence("game_version", "1.21.4", "trusted_metadata", NOW),
    )
    assessment = assess_workload(facts)
    strategy = UpdateStrategy(
        strategy_id="paper_egg_reinstall",
        workload="minecraft_java",
        software="Paper",
        installation_method="pterodactyl_egg",
        kind="egg_reinstall",
        source_url="https://docs.papermc.io/paper/",
        egg_uuid=EGG,
        enabled=True,
        reviewed=True,
        preservation_verified=True,
        backup_verified=True,
        rollback_verified=True,
    )
    return resolve_update_strategy(
        assessment,
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=(strategy,),
        now=NOW,
    )


def _evidence(**changes):
    values = {
        "target_version": "1.21.5",
        "target_source_kind": "official_release_api",
        "target_source_url": "https://papermc.io/",
        "target_fetched_at": NOW,
        "target_expires_at": NOW + timedelta(hours=12),
        "compatibility": "compatible",
        "compatibility_source_url": "https://docs.papermc.io/",
        "compatibility_checked_at": NOW,
        "preconditions_checked_at": NOW,
        "permissions_verified": True,
        "required_disk_bytes": 2_000_000,
        "available_disk_bytes": 4_000_000,
        "backup_capable": True,
        "preservation_scope": ("worlds", "configs", "plugins"),
        "preservation_verified": True,
        "rollback_available": True,
        "rollback_method": "Restore verified pre-update backup.",
        "expected_downtime_seconds": 300,
    }
    values.update(changes)
    return UpdatePreflightEvidence(**values)


def test_complete_preflight_is_ready_only_for_customer_review():
    result = assess_update_preflight(_strategy_resolution(), _evidence(), now=NOW)
    assert result.status == "ready_for_customer_review"
    assert "No update or backup has been performed" in result.reason


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"compatibility": "unknown"}, "unknown"),
        ({"compatibility": "incompatible"}, "blocked"),
        ({"permissions_verified": False}, "blocked"),
        ({"available_disk_bytes": 1}, "blocked"),
        ({"backup_capable": False}, "blocked"),
        ({"preservation_verified": False}, "blocked"),
        ({"rollback_available": False}, "blocked"),
    ],
)
def test_missing_or_negative_preconditions_fail_closed(changes, status):
    result = assess_update_preflight(
        _strategy_resolution(), _evidence(**changes), now=NOW
    )
    assert result.status == status


def test_manually_constructed_match_cannot_bypass_strategy_safety_gates():
    unsafe_strategy = UpdateStrategy(
        strategy_id="paper_egg_reinstall",
        workload="minecraft_java",
        software="Paper",
        installation_method="pterodactyl_egg",
        kind="egg_reinstall",
        source_url="https://papermc.io/",
        egg_uuid=EGG,
        enabled=True,
        reviewed=True,
        preservation_verified=True,
        backup_verified=False,
        rollback_verified=True,
    )
    forged_match = StrategyResolution(
        "matched", unsafe_strategy, "Manually constructed resolution."
    )
    result = assess_update_preflight(forged_match, _evidence(), now=NOW)
    assert result.status == "blocked"
    assert result.reason.startswith("The selected strategy")


def test_malformed_strategy_record_cannot_pass_preflight():
    malformed_match = StrategyResolution(
        "matched", "not-a-strategy", "Manually constructed invalid resolution."
    )
    result = assess_update_preflight(malformed_match, _evidence(), now=NOW)
    assert result.status == "blocked"
    assert result.reason == "The selected strategy record is invalid."


def test_unmatched_strategy_never_passes_preflight():
    result = assess_update_preflight(
        resolve_update_strategy(
            assess_workload(()),
            installation_method="pterodactyl_egg",
            strategies=(),
        ),
        _evidence(),
        now=NOW,
    )
    assert result.status == "unknown"


def test_expired_or_stale_release_and_compatibility_evidence_is_rejected():
    expired = assess_update_preflight(
        _strategy_resolution(),
        _evidence(
            target_fetched_at=NOW - timedelta(days=2),
            target_expires_at=NOW - timedelta(days=1),
        ),
        now=NOW,
    )
    stale = assess_update_preflight(
        _strategy_resolution(),
        _evidence(target_fetched_at=NOW - timedelta(days=2)),
        now=NOW,
    )
    assert expired.status == "stale"
    stale_preconditions = assess_update_preflight(
        _strategy_resolution(),
        _evidence(preconditions_checked_at=NOW - timedelta(days=2)),
        now=NOW,
    )
    assert stale.status == "stale"
    assert stale_preconditions.status == "stale"


def test_future_dated_evidence_is_rejected():
    result = assess_update_preflight(
        _strategy_resolution(),
        _evidence(compatibility_checked_at=NOW + timedelta(hours=1)),
        now=NOW,
    )
    assert result.status == "stale"


def test_invalid_source_urls_and_preservation_scope_are_rejected():
    with pytest.raises(ValueError):
        _evidence(target_source_url="http://example.com/")
    with pytest.raises(ValueError):
        _evidence(compatibility_source_url="https://user:pass@example.com/")
    with pytest.raises(ValueError):
        _evidence(preservation_scope=())
    with pytest.raises(ValueError):
        _evidence(preservation_scope=("worlds", "../secrets"))


def test_unbounded_or_invalid_preflight_values_are_rejected():
    with pytest.raises(ValueError):
        _evidence(required_disk_bytes=True)
    with pytest.raises(ValueError):
        _evidence(expected_downtime_seconds=8 * 24 * 60 * 60)
    with pytest.raises(ValueError):
        _evidence(rollback_method=" ")


def test_invalid_freshness_policy_is_rejected():
    with pytest.raises(ValueError):
        assess_update_preflight(
            _strategy_resolution(),
            _evidence(),
            now=datetime(2026, 12, 18),
        )
    with pytest.raises(ValueError):
        assess_update_preflight(
            _strategy_resolution(),
            _evidence(),
            now=NOW,
            max_evidence_age=timedelta(seconds=1),
        )
