"""Tests for fail-closed update strategy resolution."""
from datetime import UTC, datetime, timedelta

import pytest

from orinoco.game_servers.evidence import ServerEvidence, assess_workload
from orinoco.game_servers.update_strategy import (
    UpdateStrategy,
    resolve_update_strategy,
)

NOW = datetime(2026, 12, 18, tzinfo=UTC)
EGG = "12345678-1234-1234-1234-123456789abc"


def _assessment(*, game_version="1.21.4", software_version="1.21.4-R0.1", confidence=0.95):
    facts = [
        ServerEvidence("egg_name", "Minecraft Java Paper", "pterodactyl_egg", NOW, confidence),
        ServerEvidence("egg_uuid", EGG, "pterodactyl_egg", NOW, confidence),
        ServerEvidence("live_protocol", "Minecraft Java", "live_status", NOW, confidence),
        ServerEvidence("software", "Paper", "trusted_metadata", NOW, confidence),
    ]
    if game_version is not None:
        facts.append(ServerEvidence("game_version", game_version, "trusted_metadata", NOW, confidence))
    if software_version is not None:
        facts.append(ServerEvidence("software_version", software_version, "trusted_metadata", NOW, confidence))
    return assess_workload(facts)


def _strategy(**overrides):
    values = {
        "strategy_id": "paper_egg_reinstall",
        "workload": "minecraft_java",
        "software": "Paper",
        "installation_method": "pterodactyl_egg",
        "kind": "egg_reinstall",
        "source_url": "https://docs.papermc.io/paper/",
        "egg_uuid": EGG,
        "enabled": True,
        "reviewed": True,
        "preservation_verified": True,
        "backup_verified": True,
        "rollback_verified": True,
    }
    values.update(overrides)
    return UpdateStrategy(**values)


def test_exact_reviewed_strategy_can_be_resolved_without_executing_it():
    strategy = _strategy()
    result = resolve_update_strategy(
        _assessment(),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[strategy],
        now=NOW + timedelta(minutes=1),
    )
    assert result.status == "matched"
    assert result.strategy is strategy
    assert result.reason.startswith("A reviewed strategy")


def test_reported_version_hint_is_not_accepted_as_verified_installed_version():
    assessment = assess_workload((
        ServerEvidence("egg_name", "Minecraft Java Paper", "pterodactyl_egg", NOW),
        ServerEvidence("egg_uuid", EGG, "pterodactyl_egg", NOW),
        ServerEvidence("live_protocol", "Minecraft Java", "live_status", NOW),
        ServerEvidence("software", "Paper", "trusted_metadata", NOW),
        ServerEvidence("reported_version", "1.21.4", "server_log", NOW, 0.65),
    ))
    result = resolve_update_strategy(
        assessment,
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy()],
    )
    assert result.status == "unverified"
    assert result.strategy is None


def test_unknown_workload_never_resolves_a_strategy():
    assessment = assess_workload(())
    result = resolve_update_strategy(
        assessment,
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy()],
    )
    assert result.status == "unknown"
    assert result.strategy is None


def test_unverified_game_version_never_resolves_a_strategy():
    result = resolve_update_strategy(
        _assessment(game_version=None),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy()],
    )
    assert result.status == "unverified"
    assert result.strategy is None


def test_exact_installation_method_is_required():
    result = resolve_update_strategy(
        _assessment(),
        installation_method="manual_files",
        egg_uuid=EGG,
        strategies=[_strategy()],
        now=NOW + timedelta(minutes=1),
    )
    assert result.status == "unsupported"


def test_egg_bound_strategy_requires_exact_authenticated_egg_evidence():
    strategy = _strategy()
    for selected_egg in (None, "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"):
        result = resolve_update_strategy(
            _assessment(),
            installation_method="pterodactyl_egg",
            egg_uuid=selected_egg,
            strategies=[strategy],
        )
        assert result.status == "unverified"
        assert result.strategy is None


def test_egg_bound_strategy_rejects_missing_or_conflicting_panel_egg_evidence():
    strategy = _strategy()
    missing_egg = assess_workload((
        ServerEvidence("egg_name", "Minecraft Java Paper", "pterodactyl_egg", NOW),
        ServerEvidence("live_protocol", "Minecraft Java", "live_status", NOW),
        ServerEvidence("software", "Paper", "trusted_metadata", NOW),
        ServerEvidence("game_version", "1.21.4", "trusted_metadata", NOW),
    ))
    conflicting_egg = assess_workload((
        *_assessment().evidence,
        ServerEvidence("egg_uuid", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "pterodactyl_egg", NOW),
    ))
    for assessment in (missing_egg, conflicting_egg):
        result = resolve_update_strategy(
            assessment,
            installation_method="pterodactyl_egg",
            egg_uuid=EGG,
            strategies=[strategy],
        )
        assert result.status == "unverified"
        assert result.strategy is None


@pytest.mark.parametrize(
    "gate",
    ["enabled", "reviewed", "preservation_verified", "backup_verified", "rollback_verified"],
)
def test_each_administrator_safety_gate_is_mandatory(gate):
    result = resolve_update_strategy(
        _assessment(),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy(**{gate: False})],
    )
    assert result.status == "unverified"
    assert result.strategy is None


def test_required_server_software_build_must_be_verified():
    strategy = _strategy(requires_software_version=True)
    result = resolve_update_strategy(
        _assessment(software_version=None),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[strategy],
    )
    assert result.status == "unverified"


def test_multiple_exact_matches_are_ambiguous():
    result = resolve_update_strategy(
        _assessment(),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy(), _strategy(strategy_id="paper_egg_reinstall_alt")],
        now=NOW + timedelta(minutes=1),
    )
    assert result.status == "ambiguous"
    assert result.strategy is None


def test_egg_reinstall_registry_entry_must_include_exact_profile():
    # Invalid Egg-reinstall definitions are rejected at construction time,
    # before they can enter the resolver's strategy registry.
    with pytest.raises(ValueError, match="exact Pterodactyl Egg installation method and UUID"):
        _strategy(egg_uuid=None)


def test_registry_rejects_unsafe_or_malformed_source_and_identity():
    with pytest.raises(ValueError):
        _strategy(source_url="http://docs.example.com/")
    with pytest.raises(ValueError):
        _strategy(source_url="https://user:pass@docs.example.com/")
    with pytest.raises(ValueError):
        _strategy(strategy_id="../unsafe")


def test_registry_is_bounded_and_requires_typed_entries():
    with pytest.raises(ValueError):
        resolve_update_strategy(
            _assessment(),
            installation_method="pterodactyl_egg",
            egg_uuid=EGG,
            strategies=[_strategy()] * 257,
            now=NOW + timedelta(minutes=1),
        )
    with pytest.raises(ValueError):
        resolve_update_strategy(
            _assessment(),
            installation_method="pterodactyl_egg",
            egg_uuid=EGG,
            strategies=[object()],
            now=NOW + timedelta(minutes=1),
        )



def test_game_version_from_live_status_is_not_accepted_as_installed_version_evidence():
    assessment = assess_workload((
        ServerEvidence("egg_name", "Minecraft Java Paper", "pterodactyl_egg", NOW),
        ServerEvidence("live_protocol", "Minecraft Java", "live_status", NOW),
        ServerEvidence("software", "Paper", "trusted_metadata", NOW),
        ServerEvidence("game_version", "1.21.4", "live_status", NOW),
    ))
    result = resolve_update_strategy(
        assessment,
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy()],
        now=NOW + timedelta(minutes=1),
    )
    assert result.status == "unverified"
    assert result.strategy is None


def test_stale_or_future_dated_evidence_cannot_resolve_a_strategy():
    stale = resolve_update_strategy(
        _assessment(),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy()],
        now=NOW + timedelta(days=2),
        max_evidence_age=timedelta(hours=24),
    )
    future = resolve_update_strategy(
        _assessment(),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy()],
        now=NOW - timedelta(hours=1),
    )
    assert stale.status == "unverified"
    assert future.status == "unverified"


def test_low_confidence_workload_evidence_cannot_resolve_a_strategy():
    result = resolve_update_strategy(
        _assessment(confidence=0.6),
        installation_method="pterodactyl_egg",
        egg_uuid=EGG,
        strategies=[_strategy()],
        now=NOW + timedelta(minutes=1),
    )
    assert result.status == "unverified"


def test_invalid_evidence_freshness_policy_is_rejected():
    with pytest.raises(ValueError):
        resolve_update_strategy(
            _assessment(),
            installation_method="pterodactyl_egg",
            egg_uuid=EGG,
            strategies=[_strategy()],
            now=datetime(2026, 12, 18),
        )
    with pytest.raises(ValueError):
        resolve_update_strategy(
            _assessment(),
            installation_method="pterodactyl_egg",
            egg_uuid=EGG,
            strategies=[_strategy()],
            max_evidence_age=timedelta(seconds=10),
        )
