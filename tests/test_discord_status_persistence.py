"""Tenant and guild isolation tests for Discord status-post persistence."""

import sqlite3
from datetime import UTC, datetime

import pytest

from orinoco.db import (
    DiscordPanelAccountError,
    create_user,
    disable_discord_server_status_subscription,
    enable_discord_server_status_subscription,
    initialise_database,
    list_discord_server_status_subscriptions,
    set_discord_server_status_message,
    unlink_discord_panel_account,
)


def _seed_discord_panel_account(database, *, username, discord_user_id, panel_account_id):
    user = create_user(username, "a-long-test-password-123", database_path=database)
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            INSERT INTO discord_account_links (discord_user_id, user_id, linked_at)
            VALUES (?, ?, ?)
            """,
            (discord_user_id, user.id, now),
        )
        connection.execute(
            """
            INSERT INTO discord_pterodactyl_accounts (
                discord_user_id, panel_account_id, panel_username, panel_origin,
                encrypted_token, is_default, linked_at, last_verified_at
            ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                discord_user_id, panel_account_id, username,
                "https://panel.example.test", "encrypted-test-token", now, now,
            ),
        )
    return user


def _enable(database, *, user_id, discord_user_id, panel_account_id, server_identifier="server123"):
    return enable_discord_server_status_subscription(
        discord_user_id=discord_user_id,
        user_id=user_id,
        guild_id="22345678901234567",
        channel_id="32345678901234567",
        panel_account_id=panel_account_id,
        server_identifier=server_identifier,
        server_name="  Test server  ",
        database_path=database,
    )


def test_customer_can_opt_in_and_store_one_status_message_per_server(tmp_path):
    database = tmp_path / "status.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )

    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )

    assert subscription["enabled"] == 1
    assert subscription["server_name"] == "Test server"
    assert subscription["interval_seconds"] == 300
    assert subscription["effective_interval_seconds"] == 300
    assert subscription["message_id"] is None
    assert subscription["last_state"] == "unknown"
    assert set_discord_server_status_message(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        message_id="42345678901234567",
        database_path=database,
    )

    listed = list_discord_server_status_subscriptions(
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    assert len(listed) == 1
    assert listed[0]["message_id"] == "42345678901234567"


def test_status_posts_are_isolated_by_discord_customer_and_guild(tmp_path):
    database = tmp_path / "isolation.sqlite3"
    initialise_database(database)
    first = _seed_discord_panel_account(
        database, username="firstowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    second = _seed_discord_panel_account(
        database, username="secondowner", discord_user_id="52345678901234567",
        panel_account_id="456",
    )
    first_subscription = _enable(
        database, user_id=first.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )

    assert list_discord_server_status_subscriptions(
        discord_user_id="52345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    ) == []
    assert not disable_discord_server_status_subscription(
        subscription_id=first_subscription["subscription_id"],
        discord_user_id="52345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    with pytest.raises(DiscordPanelAccountError):
        _enable(
            database, user_id=first.id, discord_user_id="12345678901234567",
            panel_account_id="456",
        )


def test_opt_out_invalidates_lease_and_unlinking_panel_account_disables_posts(tmp_path):
    database = tmp_path / "opt-out.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET lease_token = 'active-lease', lease_until = ?
            WHERE subscription_id = ?
            """,
            ("2026-12-18T00:00:00+00:00", subscription["subscription_id"]),
        )

    assert unlink_discord_panel_account(
        "12345678901234567", "123", database_path=database
    )
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """
            SELECT enabled, lease_token, lease_until
            FROM discord_server_status_subscriptions
            WHERE subscription_id = ?
            """,
            (subscription["subscription_id"],),
        ).fetchone()
    assert row == (0, None, None)


def test_status_post_input_validation_rejects_untrusted_identifiers(tmp_path):
    database = tmp_path / "validation.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    with pytest.raises(ValueError):
        enable_discord_server_status_subscription(
            discord_user_id="not-a-snowflake",
            user_id=user.id,
            guild_id="22345678901234567",
            channel_id="32345678901234567",
            panel_account_id="123",
            server_identifier="server123",
            database_path=database,
        )
    with pytest.raises(ValueError):
        _enable(
            database, user_id=user.id, discord_user_id="12345678901234567",
            panel_account_id="123", server_identifier="../other-server",
        )
