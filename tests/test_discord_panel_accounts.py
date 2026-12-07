"""Tests for Discord-native multi-account Pterodactyl linking."""
import pytest

from orinoco.db import (
    DiscordPanelAccountError,
    delete_discord_panel_account,
    get_discord_panel_account,
    initialise_database,
    list_discord_panel_accounts,
    record_discord_panel_link_attempt,
    save_discord_panel_account,
    set_discord_panel_default_account,
)


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "discord-panel.sqlite3"
    initialise_database(path)
    return path


def save(discord_id, panel_id, username, database):
    save_discord_panel_account(
        discord_id,
        panel_id,
        username,
        "https://panel.example.test",
        f"encrypted-token-{panel_id}",
        database_path=database,
    )


def test_discord_panel_accounts_support_multiple_accounts_and_safe_listing(database):
    discord_id = "12345678901234567"
    save(discord_id, "41", "customer-one", database)
    save(discord_id, "42", "customer-two", database)

    records = list_discord_panel_accounts(discord_id, database_path=database)
    assert len(records) == 2
    assert sum(bool(record["is_default"]) for record in records) == 1
    assert all("encrypted_token" not in record for record in records)

    active = next(record for record in records if record["is_default"])
    assert active["panel_username"] == "customer-one"
    assert get_discord_panel_account(discord_id, "42", database_path=database)["encrypted_token"] == "encrypted-token-42"


def test_panel_account_cannot_be_linked_to_another_discord_identity(database):
    save("12345678901234567", "41", "customer-one", database)
    with pytest.raises(DiscordPanelAccountError):
        save("22345678901234567", "41", "customer-one", database)


def test_default_selection_and_unlink_are_scoped_to_discord_identity(database):
    discord_id = "12345678901234567"
    save(discord_id, "41", "customer-one", database)
    save(discord_id, "42", "customer-two", database)

    assert set_discord_panel_default_account(discord_id, "42", database_path=database)
    assert get_discord_panel_account(discord_id, database_path=database)["panel_account_id"] == "42"
    assert not set_discord_panel_default_account("22345678901234567", "42", database_path=database)

    assert delete_discord_panel_account(discord_id, "42", database_path=database)
    remaining = list_discord_panel_accounts(discord_id, database_path=database)
    assert len(remaining) == 1
    assert remaining[0]["panel_account_id"] == "41"
    assert remaining[0]["is_default"]


def test_link_attempts_are_rate_limited_per_discord_identity(database):
    discord_id = "12345678901234567"
    assert all(
        record_discord_panel_link_attempt(discord_id, database_path=database)
        for _ in range(5)
    )
    assert not record_discord_panel_link_attempt(discord_id, database_path=database)
    assert record_discord_panel_link_attempt("22345678901234567", database_path=database)
