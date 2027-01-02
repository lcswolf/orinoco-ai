"""Tests for public game hosting discovery and catalogue boundaries."""

import asyncio
from datetime import UTC, datetime, timedelta

from orinoco.game_servers.discovery import (
    build_game_availability_reference,
    build_game_availability_reference_with_panel,
    format_broad_game_availability_reply,
)


def _status(monkeypatch, *, status="current", entries=None, fetched_at=None):
    from orinoco.game_servers import discovery

    monkeypatch.setattr(
        discovery,
        "get_catalogue_status",
        lambda **_kwargs: {
            "status": status,
            "entries": entries or [],
            "fetched_at": fetched_at or datetime.now(UTC).isoformat(),
        },
    )


def test_broad_game_question_offers_popular_choices_and_asks_follow_up(monkeypatch):
    _status(monkeypatch, entries=[{"name": "Valheim"}])
    result = build_game_availability_reference("What game servers are available?")
    assert result is not None
    assert "Minecraft" in result
    assert "Rust" in result
    assert "Palworld" in result
    assert "Did you have a particular game in mind?" in result
    assert "not a promise" in result


def test_broad_game_availability_reply_is_deterministic_and_sets_expectations():
    result = format_broad_game_availability_reply("What game servers are available?")
    assert result is not None
    assert "Minecraft" in result
    assert "Rust" in result
    assert "Valheim" in result
    assert "not a promise" in result
    assert "Did you have a particular game in mind?" in result


def test_welsh_broad_game_availability_reply_is_deterministic():
    result = format_broad_game_availability_reply("Pa gemau sydd ar gael?")
    assert result is not None
    assert "gweinyddion gemau" in result
    assert "Rhestr gychwynnol" in result
    assert "Oedd gêm benodol mewn golwg?" in result


def test_unrelated_question_does_not_get_deterministic_game_reply():
    assert format_broad_game_availability_reply("How do I change my password?") is None


def test_welsh_broad_game_question_is_recognised(monkeypatch):
    _status(monkeypatch)
    result = build_game_availability_reference("Pa gemau sydd ar gael?")
    assert result is not None
    assert "game hosting" in result.lower()
    assert "same language as the customer" in result
    assert "ask naturally in Welsh" in result


def test_upstream_catalogue_candidate_requires_admin_review_before_availability(monkeypatch):
    _status(monkeypatch, entries=[{"name": "Valheim"}])
    result = build_game_availability_reference("Do you support Valheim?")
    assert result is not None
    assert "Valheim" in result
    assert "candidate source" in result
    assert "fetched, security-reviewed, approved, imported" in result
    assert "source found; awaiting administrator review" in result
    assert "Do not claim 'yes, we host it'" in result
    assert "promise availability" in result
    assert "Do not expose internal preparation steps" in result
    assert "promise an exact turnaround" in result


def test_missing_named_game_is_research_required_not_unsupported(monkeypatch):
    _status(monkeypatch, entries=[{"name": "Valheim"}])
    result = build_game_availability_reference("Can I host Factorio?")
    assert result is not None
    assert "pass a request to our team" in result
    assert "do not tell the customer it is impossible" in result.casefold()
    assert "Offer to escalate" in result


def test_stale_catalogue_never_claims_availability(monkeypatch):
    old = (datetime.now(UTC) - timedelta(days=31)).isoformat()
    _status(monkeypatch, entries=[{"name": "Valheim"}], fetched_at=old)
    result = build_game_availability_reference("Do you support Valheim?")
    assert result is not None
    assert "pass the request to the Cymru Hosting team" in result
    assert "Do not guess" in result


def test_future_catalogue_timestamp_is_not_treated_as_fresh(monkeypatch):
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    _status(monkeypatch, entries=[{"name": "Valheim"}], fetched_at=future)
    result = build_game_availability_reference("Do you support Valheim?")
    assert result is not None
    assert "availability could not be verified right now" in result
    assert "pass the request to the Cymru Hosting team" in result
    assert "Do not guess" in result
    assert "Yes, we can set up" not in result


def test_unrelated_question_has_no_discovery_reference(monkeypatch):
    _status(monkeypatch)
    assert build_game_availability_reference("How do I change my password?") is None



def test_named_game_confirmed_by_live_panel_inventory_is_available(monkeypatch):
    from orinoco.game_servers import discovery

    async def panel_inventory():
        return {
            "panel_version_family": "1.x",
            "eggs": [{"name": "Valheim Dedicated Server"}],
        }

    monkeypatch.setattr(discovery, "list_installed_eggs", panel_inventory, raising=False)
    # The lazy import inside the helper resolves the actual adapter module;
    # patch it there to avoid any network or credential access.
    from orinoco.hosting import application_api
    monkeypatch.setattr(application_api, "list_installed_eggs", panel_inventory)

    result = asyncio.run(build_game_availability_reference_with_panel("Do you support Valheim?"))
    assert result is not None
    assert "already installed and selectable" in result
    assert "available" in result
    assert "customer server has been created" in result


def test_panel_inventory_failure_falls_back_to_conservative_catalogue(monkeypatch):
    from orinoco.hosting import application_api

    async def unavailable():
        raise RuntimeError("private provider detail must not leak")

    monkeypatch.setattr(application_api, "list_installed_eggs", unavailable)
    _status(monkeypatch, entries=[{"name": "Valheim"}])
    result = asyncio.run(build_game_availability_reference_with_panel("Do you support Valheim?"))
    assert result is not None
    assert "candidate source" in result
    assert "private provider detail" not in result



def test_generic_support_word_does_not_match_unrelated_installed_setup(monkeypatch):
    from orinoco.hosting import application_api

    async def panel_inventory():
        return {
            "panel_version_family": "1.x",
            "eggs": [{"name": "Support Tool"}],
        }

    monkeypatch.setattr(application_api, "list_installed_eggs", panel_inventory)
    _status(monkeypatch, entries=[{"name": "Valheim"}])
    result = asyncio.run(build_game_availability_reference_with_panel("Do you support Valheim?"))
    assert result is not None
    assert "already installed and selectable" not in result
    assert "candidate source" in result
