"""Tenant and guild isolation tests for Discord status-post persistence."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from orinoco.db import (
    DiscordPanelAccountError,
    claim_due_discord_server_status_subscriptions,
    complete_discord_server_status_check,
    create_user,
    delete_hosting_client_credential,
    disable_discord_server_status_subscription,
    disable_hosting_monitoring_subscription,
    discord_server_status_lease_is_current,
    enable_discord_server_status_subscription,
    enable_hosting_monitoring_subscription,
    initialise_database,
    list_discord_server_status_subscriptions,
    release_hosting_monitoring_capacity_lease,
    save_hosting_client_credential,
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
    with pytest.raises(ValueError, match="already active"):
        _enable(
            database, user_id=user.id, discord_user_id="12345678901234567",
            panel_account_id="123",
        )

    assert subscription["enabled"] == 1
    assert subscription["server_name"] == "Test server"
    assert subscription["interval_seconds"] == 300
    assert subscription["effective_interval_seconds"] == 300
    assert subscription["message_id"] is None
    assert subscription["last_state"] == "unknown"
    assert subscription["last_success_state"] == "unknown"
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
        connection.execute(
            """
            INSERT INTO hosting_monitoring_capacity_leases (
                lease_token, lease_kind, user_id, server_identifier, lease_until, created_at
            ) VALUES ('active-lease', 'scheduled', ?, ?, ?, ?)
            """,
            (user.id, "server123", "2026-12-18T00:00:00+00:00", "2026-12-17T23:59:00+00:00"),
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
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = 'active-lease'"
        ).fetchone() is None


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


NOW = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)


def _make_due_with_message(database, subscription, message_id):
    assert set_discord_server_status_message(
        subscription_id=subscription["subscription_id"],
        discord_user_id=str(subscription["discord_user_id"]),
        guild_id=str(subscription["guild_id"]),
        message_id=message_id,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET next_due_at = ?
            WHERE subscription_id = ?
            """,
            (NOW.isoformat(), subscription["subscription_id"]),
        )


def test_due_status_claims_are_globally_bounded_and_fair_per_customer(tmp_path):
    database = tmp_path / "claims.sqlite3"
    initialise_database(database)
    first = _seed_discord_panel_account(
        database, username="firstowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    second = _seed_discord_panel_account(
        database, username="secondowner", discord_user_id="52345678901234567",
        panel_account_id="456",
    )
    first_one = _enable(
        database, user_id=first.id, discord_user_id="12345678901234567",
        panel_account_id="123", server_identifier="server001",
    )
    first_two = _enable(
        database, user_id=first.id, discord_user_id="12345678901234567",
        panel_account_id="123", server_identifier="server002",
    )
    second_one = _enable(
        database, user_id=second.id, discord_user_id="52345678901234567",
        panel_account_id="456", server_identifier="server003",
    )
    _make_due_with_message(database, first_one, "42345678901234567")
    _make_due_with_message(database, first_two, "42345678901234568")
    _make_due_with_message(database, second_one, "42345678901234569")

    claims = claim_due_discord_server_status_subscriptions(
        now=NOW, limit=4, max_concurrency=2, database_path=database
    )
    assert len(claims) == 2
    assert len({item["user_id"] for item in claims}) == 2
    assert all(item["lease_token"] for item in claims)
    with sqlite3.connect(database) as connection:
        shared_tokens = {
            row[0] for row in connection.execute(
                "SELECT lease_token FROM hosting_monitoring_capacity_leases WHERE lease_kind = 'scheduled'"
            )
        }
    assert {item["lease_token"] for item in claims} <= shared_tokens
    assert claim_due_discord_server_status_subscriptions(
        now=NOW, limit=4, max_concurrency=2, database_path=database
    ) == []


def test_status_check_completion_updates_freshness_and_rejects_stale_lease(tmp_path):
    database = tmp_path / "completion.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]

    assert complete_discord_server_status_check(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        state="online",
        success=True,
        effective_interval_seconds=480,
        latency_ms=123,
        now=NOW,
        database_path=database,
    )
    assert not complete_discord_server_status_check(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        state="online",
        success=True,
        effective_interval_seconds=480,
        latency_ms=123,
        now=NOW,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """
            SELECT last_state, last_success_state, failure_count, stable_successes,
                   effective_interval_seconds, last_latency_ms,
                   last_success_at, lease_token, lease_until
            FROM discord_server_status_subscriptions
            WHERE subscription_id = ?
            """,
            (subscription["subscription_id"],),
        ).fetchone()
    assert row == (
        "online", "online", 0, 1, 480, 123, NOW.isoformat(), None, None
    )


def test_inconclusive_status_completion_increments_failure_and_does_not_claim_offline(tmp_path):
    database = tmp_path / "inconclusive.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]

    assert complete_discord_server_status_check(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        state="inconclusive",
        success=False,
        effective_interval_seconds=900,
        now=NOW,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """
            SELECT last_state, last_success_state, failure_count, stable_successes,
                   last_success_at, effective_interval_seconds
            FROM discord_server_status_subscriptions
            WHERE subscription_id = ?
            """,
            (subscription["subscription_id"],),
        ).fetchone()
    assert row == ("inconclusive", "unknown", 1, 0, None, 900)


def test_expired_status_lease_cannot_overwrite_a_newer_observation(tmp_path):
    database = tmp_path / "expired-lease.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, lease_seconds=30, database_path=database
    )[0]

    assert not complete_discord_server_status_check(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        state="online",
        success=True,
        effective_interval_seconds=300,
        now=NOW.replace(minute=1),
        database_path=database,
    )



def test_reenabling_status_post_resets_stale_observations_but_keeps_message_id(tmp_path):
    database = tmp_path / "reenable.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]
    assert complete_discord_server_status_check(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        state="online",
        success=True,
        effective_interval_seconds=900,
        latency_ms=250,
        now=NOW,
        database_path=database,
    )
    assert disable_discord_server_status_subscription(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )

    reenabled = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    assert reenabled["enabled"] == 1
    assert reenabled["message_id"] == "42345678901234567"
    assert reenabled["last_state"] == "unknown"
    assert reenabled["last_success_state"] == "unknown"
    assert reenabled["last_success_at"] is None
    assert reenabled["last_checked_at"] is None
    assert reenabled["effective_interval_seconds"] == 300
    assert reenabled["last_latency_ms"] is None
    assert reenabled["failure_count"] == 0
    assert reenabled["stable_successes"] == 0



def test_exact_status_lease_validation_rejects_expired_or_revoked_lease(tmp_path):
    database = tmp_path / "lease-current.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, lease_seconds=30, database_path=database
    )[0]

    assert discord_server_status_lease_is_current(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        now=NOW,
        database_path=database,
    )
    assert not discord_server_status_lease_is_current(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        now=NOW.replace(minute=1),
        database_path=database,
    )
    assert disable_discord_server_status_subscription(
        subscription_id=claim["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    assert not discord_server_status_lease_is_current(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        now=NOW,
        database_path=database,
    )



def test_initial_successful_status_is_recorded_as_last_success(tmp_path):
    database = tmp_path / "initial-success.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = enable_discord_server_status_subscription(
        discord_user_id="12345678901234567",
        user_id=user.id,
        guild_id="22345678901234567",
        channel_id="32345678901234567",
        panel_account_id="123",
        server_identifier="server123",
        initial_state="online",
        initial_latency_ms=125,
        database_path=database,
    )
    assert subscription["last_state"] == "online"
    assert subscription["last_success_state"] == "online"
    assert subscription["last_success_at"] is not None
    assert subscription["last_checked_at"] is not None
    assert subscription["last_latency_ms"] == 125
    assert subscription["stable_successes"] == 1



def test_one_customer_can_configure_two_guilds_without_cross_guild_revocation(tmp_path):
    database = tmp_path / "guild-isolation.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="multi_guild_owner",
        discord_user_id="12345678901234567", panel_account_id="123",
    )
    first = enable_discord_server_status_subscription(
        discord_user_id="12345678901234567",
        user_id=user.id,
        guild_id="22345678901234567",
        channel_id="32345678901234567",
        panel_account_id="123",
        server_identifier="server123",
        database_path=database,
    )
    second = enable_discord_server_status_subscription(
        discord_user_id="12345678901234567",
        user_id=user.id,
        guild_id="52345678901234567",
        channel_id="62345678901234567",
        panel_account_id="123",
        server_identifier="server123",
        database_path=database,
    )

    assert first["subscription_id"] != second["subscription_id"]
    assert len(list_discord_server_status_subscriptions(
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )) == 1
    assert len(list_discord_server_status_subscriptions(
        discord_user_id="12345678901234567",
        guild_id="52345678901234567",
        database_path=database,
    )) == 1

    assert disable_discord_server_status_subscription(
        subscription_id=first["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    remaining = list_discord_server_status_subscriptions(
        discord_user_id="12345678901234567",
        guild_id="52345678901234567",
        database_path=database,
    )
    assert len(remaining) == 1
    assert remaining[0]["enabled"] == 1



def test_stale_worker_cannot_disable_a_subscription_after_customer_reenables_it(tmp_path):
    database = tmp_path / "stale-worker-revoke.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]

    assert disable_discord_server_status_subscription(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    reenabled = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    assert reenabled["enabled"] == 1

    assert not disable_discord_server_status_subscription(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        expected_lease_token=claim["lease_token"],
        database_path=database,
    )
    current = list_discord_server_status_subscriptions(
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    assert len(current) == 1
    assert current[0]["enabled"] == 1


def test_worker_can_disable_only_its_current_unexpired_lease(tmp_path):
    database = tmp_path / "lease-revoke.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim_now = datetime.now(UTC)
    claim = claim_due_discord_server_status_subscriptions(
        now=claim_now, database_path=database
    )[0]

    assert disable_discord_server_status_subscription(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        expected_lease_token=claim["lease_token"],
        now=claim_now,
        database_path=database,
    )
    current = list_discord_server_status_subscriptions(
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    assert current[0]["enabled"] == 0



def test_worker_cannot_revoke_an_expired_status_lease(tmp_path):
    database = tmp_path / "expired-revoke.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim_now = NOW
    claim = claim_due_discord_server_status_subscriptions(
        now=claim_now, lease_seconds=30, database_path=database
    )[0]

    assert not disable_discord_server_status_subscription(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        expected_lease_token=claim["lease_token"],
        now=claim_now + timedelta(seconds=31),
        database_path=database,
    )
    current = list_discord_server_status_subscriptions(
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        database_path=database,
    )
    assert current[0]["enabled"] == 1



def test_expired_worker_cannot_revoke_a_reenabled_subscription_with_a_new_lease(tmp_path):
    database = tmp_path / "re-enabled-lease.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="statusowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    first = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]
    assert disable_discord_server_status_subscription(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        expected_lease_token=first["lease_token"],
        now=NOW,
        database_path=database,
    )

    reenabled = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, reenabled, "42345678901234567")
    second = claim_due_discord_server_status_subscriptions(
        now=NOW + timedelta(seconds=1), database_path=database
    )[0]
    assert second["lease_token"] != first["lease_token"]

    assert not disable_discord_server_status_subscription(
        subscription_id=subscription["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        expected_lease_token=first["lease_token"],
        now=NOW + timedelta(seconds=2),
        database_path=database,
    )
    assert discord_server_status_lease_is_current(
        subscription_id=subscription["subscription_id"],
        lease_token=second["lease_token"],
        now=NOW + timedelta(seconds=2),
        database_path=database,
    )



def test_discord_status_claim_respects_shared_panel_capacity_leases(tmp_path):
    database = tmp_path / "shared-capacity.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="capacityowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            INSERT INTO hosting_monitoring_capacity_leases (
                lease_token, lease_kind, user_id, server_identifier, lease_until, created_at
            ) VALUES (?, 'scheduled', ?, ?, ?, ?)
            """,
            (
                "existing-monitoring-lease-token",
                user.id,
                "anotherServer",
                (NOW + timedelta(seconds=60)).isoformat(),
                NOW.isoformat(),
            ),
        )

    assert claim_due_discord_server_status_subscriptions(
        now=NOW, max_concurrency=1, database_path=database
    ) == []


def test_status_claim_and_completion_release_the_shared_panel_capacity_lease(tmp_path):
    database = tmp_path / "shared-capacity-release.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="capacityowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
            (claim["lease_token"],),
        ).fetchone() is not None

    assert complete_discord_server_status_check(
        subscription_id=claim["subscription_id"],
        lease_token=claim["lease_token"],
        state="online",
        success=True,
        effective_interval_seconds=300,
        now=NOW,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = ?",
            (claim["lease_token"],),
        ).fetchone() is None


def test_status_opt_out_releases_the_shared_panel_capacity_lease(tmp_path):
    database = tmp_path / "shared-capacity-optout.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="capacityowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]

    assert disable_discord_server_status_subscription(
        subscription_id=claim["subscription_id"],
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        expected_lease_token=claim["lease_token"],
        now=NOW,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = ?",
            (claim["lease_token"],),
        ).fetchone() is None



def test_discord_status_claim_honours_shared_panel_retry_after(tmp_path):
    database = tmp_path / "shared-provider-backoff.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="backoffowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE hosting_monitoring_provider_state SET retry_after_until = ? WHERE id = 1",
            ((NOW + timedelta(minutes=10)).isoformat(),),
        )

    assert claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    ) == []



def test_disabling_customer_monitoring_does_not_release_discord_status_capacity(tmp_path):
    database = tmp_path / "separate-capacity-leases.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="sharedcapacity", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    save_hosting_client_credential(
        user.id,
        "https://panel.example.test",
        "encrypted-monitoring-token",
        database_path=database,
    )
    enable_hosting_monitoring_subscription(
        user.id, "server123", "Test server", database_path=database
    )
    status = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, status, "42345678901234567")
    status_claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]

    monitor_token = "monitor-capacity-lease-token-12345"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET lease_token = ?, lease_until = ?
            WHERE user_id = ? AND server_identifier = ?
            """,
            (
                monitor_token,
                (NOW + timedelta(seconds=120)).isoformat(),
                user.id,
                "server123",
            ),
        )
        connection.execute(
            """
            INSERT INTO hosting_monitoring_capacity_leases (
                lease_token, lease_kind, user_id, server_identifier, lease_until, created_at
            ) VALUES (?, 'scheduled', ?, ?, ?, ?)
            """,
            (
                monitor_token, user.id, "server123",
                (NOW + timedelta(seconds=120)).isoformat(), NOW.isoformat(),
            ),
        )

    assert disable_hosting_monitoring_subscription(
        user.id, "server123", database_path=database
    )
    with sqlite3.connect(database) as connection:
        tokens = {
            row[0] for row in connection.execute(
                "SELECT lease_token FROM hosting_monitoring_capacity_leases"
            )
        }
    assert status_claim["lease_token"] in tokens
    assert monitor_token not in tokens



def test_generic_panel_credential_cleanup_preserves_status_and_inflight_on_demand_capacity(tmp_path):
    database = tmp_path / "credential-cleanup-capacity.sqlite3"
    initialise_database(database)
    user = _seed_discord_panel_account(
        database, username="credentialowner", discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    subscription = _enable(
        database, user_id=user.id, discord_user_id="12345678901234567",
        panel_account_id="123",
    )
    _make_due_with_message(database, subscription, "42345678901234567")
    claim = claim_due_discord_server_status_subscriptions(
        now=NOW, database_path=database
    )[0]
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            INSERT INTO hosting_monitoring_capacity_leases (
                lease_token, lease_kind, user_id, server_identifier, lease_until, created_at
            ) VALUES ('on-demand-capacity-lease-token-123456', 'on_demand', ?, ?, ?, ?)
            """,
            (
                user.id, "server456",
                (NOW + timedelta(seconds=60)).isoformat(), NOW.isoformat(),
            ),
        )

    save_hosting_client_credential(
        user.id,
        "https://panel.example.test",
        "encrypted-generic-token",
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = ?",
            (claim["lease_token"],),
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = 'on-demand-capacity-lease-token-123456'"
        ).fetchone() is not None

    assert delete_hosting_client_credential(user.id, database_path=database)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = ?",
            (claim["lease_token"],),
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = 'on-demand-capacity-lease-token-123456'"
        ).fetchone() is not None

    assert release_hosting_monitoring_capacity_lease(
        "on-demand-capacity-lease-token-123456", database_path=database
    )
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = 'on-demand-capacity-lease-token-123456'"
        ).fetchone() is None
        assert connection.execute(
            "SELECT 1 FROM hosting_monitoring_capacity_leases WHERE lease_token = ?",
            (claim["lease_token"],),
        ).fetchone() is not None
