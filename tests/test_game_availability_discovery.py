"""Tests for public game hosting discovery and catalogue boundaries."""

from datetime import UTC, datetime, timedelta

from orinoco.game_servers.discovery import build_game_availability_reference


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


def test_welsh_broad_game_question_is_recognised(monkeypatch):
    _status(monkeypatch)
    result = build_game_availability_reference("Pa gemau sydd ar gael?")
    assert result is not None
    assert "game hosting" in result.lower()
    assert "Did you have a particular game in mind?" in result


def test_named_game_with_available_option_gets_confident_yes_and_admin_setup(monkeypatch):
    _status(monkeypatch, entries=[{"name": "Valheim"}])
    result = build_game_availability_reference("Do you support Valheim?")
    assert result is not None
    assert "Valheim" in result
    assert "Yes, we can set up a Valheim server for you." in result
    assert "Yes, we can get one set up for you." in result
    assert "Do not explain internal preparation steps" in result
    assert "mention administrators" in result
    assert "Do not promise an exact turnaround" in result
    assert "installation definitions" in result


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


def test_unrelated_question_has_no_discovery_reference(monkeypatch):
    _status(monkeypatch)
    assert build_game_availability_reference("How do I change my password?") is None
