"""Tests for Discord-native multi-account Pterodactyl customer linking."""
import sqlite3

import pytest

from orinoco.db import (
    DiscordPanelAccountError,
    activate_discord_panel_account,
    delete_discord_panel_account,
    get_hosting_client_credential,
    get_discord_panel_account,
    get_discord_panel_customer_user_id,
    get_or_create_discord_guest_user_id,
    initialise_database,
    list_discord_panel_accounts,
    save_discord_panel_account,
    set_discord_panel_default_account,
    unlink_discord_panel_account,
)


def _save(database, discord_id, account_id, username, token):
    save_discord_panel_account(
        discord_id,
        account_id,
        username,
        "https://panel.example.test",
        token,
        database_path=database,
    )


def test_discord_identity_can_link_multiple_panel_accounts_and_select_one(tmp_path):
    database = tmp_path / "discord-panel-accounts.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-one")
    _save(database, discord_id, "202", "SecondPanel", "encrypted-token-two")

    records = list_discord_panel_accounts(discord_id, database_path=database)
    assert len(records) == 2
    assert sum(bool(item["is_default"]) for item in records) == 1
    assert all("encrypted_token" not in item for item in records)

    assert set_discord_panel_default_account(discord_id, "202", database_path=database) is True
    selected = get_discord_panel_account(discord_id, database_path=database)
    assert selected is not None
    assert selected["panel_account_id"] == "202"
    assert selected["encrypted_token"] == "encrypted-token-two"
    assert selected["is_default"] is True


def test_panel_account_cannot_be_linked_to_two_discord_identities(tmp_path):
    database = tmp_path / "discord-panel-unique.sqlite3"
    initialise_database(database)
    _save(database, "123456789012345678", "101", "WaynePanel", "encrypted-token-one")

    with pytest.raises(DiscordPanelAccountError, match="already linked"):
        _save(database, "223456789012345678", "101", "WaynePanel", "encrypted-token-two")


def test_panel_account_username_is_verified_and_replacement_rotates_credential(tmp_path):
    database = tmp_path / "discord-panel-replace.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-one")
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-rotated")

    selected = get_discord_panel_account(discord_id, "101", database_path=database)
    assert selected is not None
    assert selected["encrypted_token"] == "encrypted-token-rotated"
    with pytest.raises(DiscordPanelAccountError, match="invalid account username"):
        _save(database, discord_id, "102", "bad username", "encrypted-token")


def test_unlinking_default_selects_remaining_account_and_guest_identity_is_isolated(tmp_path):
    database = tmp_path / "discord-panel-unlink.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-one")
    _save(database, discord_id, "202", "SecondPanel", "encrypted-token-two")
    guest_id = get_or_create_discord_guest_user_id(discord_id, database_path=database)
    assert get_discord_panel_customer_user_id(discord_id, database_path=database) == guest_id

    assert delete_discord_panel_account(discord_id, "101", database_path=database) is True
    remaining = list_discord_panel_accounts(discord_id, database_path=database)
    assert len(remaining) == 1
    assert remaining[0]["panel_account_id"] == "202"
    assert remaining[0]["is_default"] is True
    assert get_discord_panel_customer_user_id(discord_id, database_path=database) == guest_id

    assert delete_discord_panel_account(discord_id, "202", database_path=database) is True
    assert get_discord_panel_customer_user_id(discord_id, database_path=database) is None


def test_discord_panel_link_attempts_are_rate_limited_per_identity(tmp_path):
    from orinoco.db import record_discord_panel_link_attempt

    database = tmp_path / "discord-panel-rate-limit.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    for _ in range(5):
        assert record_discord_panel_link_attempt(discord_id, database_path=database) is True
    assert record_discord_panel_link_attempt(discord_id, database_path=database) is False
    assert record_discord_panel_link_attempt("223456789012345678", database_path=database) is True


def test_active_credential_switch_and_unlink_are_atomic(tmp_path):
    database = tmp_path / "discord-panel-atomic.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-one")
    _save(database, discord_id, "202", "SecondPanel", "encrypted-token-two")
    guest_id = get_or_create_discord_guest_user_id(discord_id, database_path=database)

    assert activate_discord_panel_account(discord_id, "101", database_path=database) is True
    active = get_hosting_client_credential(guest_id, database_path=database)
    assert active is not None and active["encrypted_token"] == "encrypted-token-one"

    assert activate_discord_panel_account(discord_id, "202", database_path=database) is True
    active = get_hosting_client_credential(guest_id, database_path=database)
    assert active is not None and active["encrypted_token"] == "encrypted-token-two"

    assert unlink_discord_panel_account(discord_id, "202", database_path=database) is True
    remaining = list_discord_panel_accounts(discord_id, database_path=database)
    active = get_hosting_client_credential(guest_id, database_path=database)
    assert len(remaining) == 1 and remaining[0]["panel_account_id"] == "101"
    assert active is not None and active["encrypted_token"] == "encrypted-token-one"

    assert unlink_discord_panel_account(discord_id, "101", database_path=database) is True
    assert get_hosting_client_credential(guest_id, database_path=database) is None


def test_first_link_persists_active_credential_when_guest_identity_preexists(tmp_path):
    database = tmp_path / "discord-panel-first-link.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    guest_id = get_or_create_discord_guest_user_id(discord_id, database_path=database)
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-one")

    active = get_hosting_client_credential(guest_id, database_path=database)
    assert active is not None
    assert active["encrypted_token"] == "encrypted-token-one"
    assert active["panel_origin"] == "https://panel.example.test"


def test_linked_panel_account_recovers_missing_guest_identity_and_credential(tmp_path):
    import sqlite3

    database = tmp_path / "discord-panel-recovery.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-one")
    original_guest_id = get_or_create_discord_guest_user_id(
        discord_id, database_path=database
    )

    # Simulate a partial/corrupt database state: the verified Panel link
    # remains, but its companion Discord guest mapping has disappeared.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM discord_guest_accounts WHERE discord_user_id = ?",
            (discord_id,),
        )

    recovered_user_id = get_discord_panel_customer_user_id(
        discord_id, database_path=database
    )
    assert recovered_user_id is not None
    assert recovered_user_id != original_guest_id
    active = get_hosting_client_credential(
        recovered_user_id, database_path=database
    )
    assert active is not None
    assert active["panel_origin"] == "https://panel.example.test"
    assert active["encrypted_token"] == "encrypted-token-one"
    assert get_discord_panel_customer_user_id(
        "223456789012345678", database_path=database
    ) is None


def test_linked_panel_account_does_not_reactivate_disabled_guest_identity(tmp_path):
    database = tmp_path / "discord-panel-disabled.sqlite3"
    initialise_database(database)
    discord_id = "123456789012345678"
    _save(database, discord_id, "101", "WaynePanel", "encrypted-token-one")
    guest_id = get_or_create_discord_guest_user_id(
        discord_id, database_path=database
    )

    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE users SET active = 0 WHERE id = ?", (guest_id,))

    assert get_discord_panel_customer_user_id(
        discord_id, database_path=database
    ) is None
