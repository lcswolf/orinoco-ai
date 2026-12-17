"""Durable private Discord delivery tests for hosting-monitoring alerts."""

import sqlite3

from orinoco.db import (
    claim_discord_hosting_notification,
    complete_discord_hosting_notification_delivery,
    create_user,
    discord_hosting_notification_lease_is_current,
    enable_hosting_monitoring_subscription,
    initialise_database,
    save_hosting_client_credential,
    set_hosting_monitoring_notifications,
)


def _notification_database(tmp_path, *, linked=True):
    database = tmp_path / "discord-monitoring.sqlite3"
    initialise_database(database)
    user = create_user("discordalerts", "a-long-test-password-123", database_path=database)
    save_hosting_client_credential(
        user.id, "https://panel.example.test", "encrypted-client-token",
        database_path=database,
    )
    enable_hosting_monitoring_subscription(
        user.id, "serveralert01", "Production Minecraft", database_path=database,
    )
    assert set_hosting_monitoring_notifications(
        user.id, "serveralert01", True, database_path=database,
    )
    with sqlite3.connect(database) as connection:
        if linked:
            connection.execute(
                "INSERT INTO discord_guest_accounts (discord_user_id, user_id, created_at) VALUES (?, ?, ?)",
                ("123456789012345678", user.id, "2026-12-17T09:00:00+00:00"),
            )
            connection.execute(
                """
                INSERT INTO discord_pterodactyl_accounts
                    (discord_user_id, panel_account_id, panel_username, panel_origin,
                     encrypted_token, is_default, linked_at, last_verified_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    "123456789012345678", "panel-account-1", "customer",
                    "https://panel.example.test", "encrypted-client-token",
                    "2026-12-17T09:00:00+00:00", "2026-12-17T09:00:00+00:00",
                ),
            )
        connection.execute(
            """
            INSERT INTO hosting_monitoring_notifications
                (user_id, server_identifier, event_key, event_type, title, body, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user.id, "serveralert01", "serveralert01:incident:1",
                "incident_started", "Hosting incident detected",
                "Production Minecraft is not reporting a healthy running state.",
                "2026-12-17T09:01:00+00:00",
            ),
        )
    return database, user.id


def test_discord_delivery_requires_current_link_and_explicit_notification_opt_in(tmp_path):
    database, _user_id = _notification_database(tmp_path, linked=False)
    assert claim_discord_hosting_notification(database_path=database) is None


def test_discord_delivery_uses_exclusive_lease_and_marks_success(tmp_path):
    database, _user_id = _notification_database(tmp_path)
    notification = claim_discord_hosting_notification(database_path=database)
    assert notification is not None
    assert notification["discord_user_id"] == "123456789012345678"
    assert notification["discord_delivery_token"]
    assert discord_hosting_notification_lease_is_current(
        int(notification["notification_id"]),
        str(notification["discord_delivery_token"]),
        database_path=database,
    )
    assert claim_discord_hosting_notification(database_path=database) is None
    assert complete_discord_hosting_notification_delivery(
        int(notification["notification_id"]),
        str(notification["discord_delivery_token"]),
        delivered=True,
        database_path=database,
    )
    assert claim_discord_hosting_notification(database_path=database) is None


def test_discord_delivery_failure_releases_lease_with_bounded_retry(tmp_path):
    database, _user_id = _notification_database(tmp_path)
    notification = claim_discord_hosting_notification(database_path=database)
    assert notification is not None
    assert complete_discord_hosting_notification_delivery(
        int(notification["notification_id"]),
        str(notification["discord_delivery_token"]),
        delivered=False,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        attempts, next_delivery = connection.execute(
            "SELECT discord_delivery_attempts, discord_next_delivery_at "
            "FROM hosting_monitoring_notifications"
        ).fetchone()
        connection.execute(
            "UPDATE hosting_monitoring_notifications SET discord_next_delivery_at = ''"
        )
    assert attempts == 1
    assert next_delivery
    retry = claim_discord_hosting_notification(database_path=database)
    assert retry is not None
    assert retry["notification_id"] == notification["notification_id"]


def test_disabling_alerts_suppresses_queued_discord_delivery(tmp_path):
    database, user_id = _notification_database(tmp_path)
    assert set_hosting_monitoring_notifications(
        user_id, "serveralert01", False, database_path=database,
    )
    assert claim_discord_hosting_notification(database_path=database) is None
