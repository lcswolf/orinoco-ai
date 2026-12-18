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
    suppress_discord_hosting_notification_delivery,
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


def test_discord_worker_sends_claimed_hosting_alert_as_private_dm(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    pytest = __import__("pytest")
    pytest.importorskip("discord")
    from orinoco.discord import worker

    sent = []
    completed = []
    claims = [{
        "notification_id": 7,
        "discord_user_id": "123456789012345678",
        "discord_delivery_token": "a" * 43,
        "title": "Hosting incident detected",
        "body": "Production Minecraft is not healthy.",
    }]

    def claim(**_kwargs):
        return claims.pop(0) if claims else None

    def complete(notification_id, token, *, delivered, **_kwargs):
        completed.append((notification_id, token, delivered))
        return True

    class Recipient:
        async def send(self, content, **kwargs):
            sent.append((content, kwargs))

    class Harness:
        async def fetch_user(self, _user_id):
            return Recipient()

    monkeypatch.setattr(worker, "discord_integration_enabled", lambda: True)
    monkeypatch.setattr(
        worker, "get_runtime_setting",
        lambda key: key in {"modules.hosting_support", "modules.hosting_monitoring"},
    )
    monkeypatch.setattr(worker, "claim_discord_hosting_notification", claim)
    monkeypatch.setattr(worker, "discord_hosting_notification_lease_is_current", lambda *a, **k: True)
    monkeypatch.setattr(worker, "complete_discord_hosting_notification_delivery", complete)

    async def stop_after_one_poll(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(worker.asyncio, "sleep", stop_after_one_poll)

    try:
        asyncio.run(worker.OrinocoDiscordClient._hosting_notification_loop(Harness()))
    except asyncio.CancelledError:
        pass

    assert len(sent) == 1
    assert sent[0][0] == "**Hosting incident detected**\nProduction Minecraft is not healthy."
    assert sent[0][1]["allowed_mentions"].to_dict() == {"parse": []}
    assert completed == [(7, "a" * 43, True)]


def test_discord_delivery_lease_is_invalidated_when_customer_relinks_identity(tmp_path):
    database, _user_id = _notification_database(tmp_path)
    notification = claim_discord_hosting_notification(database_path=database)
    assert notification is not None
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE discord_guest_accounts SET discord_user_id = ? WHERE user_id = ?",
            ("223456789012345678", notification["user_id"]),
        )
        connection.execute(
            "UPDATE discord_pterodactyl_accounts SET discord_user_id = ? WHERE discord_user_id = ?",
            ("223456789012345678", "123456789012345678"),
        )
    assert not discord_hosting_notification_lease_is_current(
        int(notification["notification_id"]),
        str(notification["discord_delivery_token"]),
        database_path=database,
    )
    assert not complete_discord_hosting_notification_delivery(
        int(notification["notification_id"]),
        str(notification["discord_delivery_token"]),
        delivered=True,
        database_path=database,
    )
    assert suppress_discord_hosting_notification_delivery(
        int(notification["notification_id"]),
        str(notification["discord_delivery_token"]),
        database_path=database,
    )
    assert claim_discord_hosting_notification(database_path=database) is None


def test_discord_notification_worker_survives_transient_claim_store_failure(monkeypatch):
    import asyncio
    from orinoco.discord import worker

    calls = 0

    def claim(**_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise sqlite3.OperationalError("temporary database busy")
        return None

    class Harness:
        pass

    monkeypatch.setattr(worker, "discord_integration_enabled", lambda: True)
    monkeypatch.setattr(
        worker, "get_runtime_setting",
        lambda key: key in {"modules.hosting_support", "modules.hosting_monitoring"},
    )
    monkeypatch.setattr(worker, "claim_discord_hosting_notification", claim)

    sleeps = 0

    async def stop_after_retry(_seconds):
        nonlocal sleeps
        sleeps += 1
        if sleeps == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(worker.asyncio, "sleep", stop_after_retry)

    try:
        asyncio.run(worker.OrinocoDiscordClient._hosting_notification_loop(Harness()))
    except asyncio.CancelledError:
        pass

    assert calls == 2


def test_discord_notification_worker_does_not_mark_sent_dm_as_failed(monkeypatch):
    import asyncio
    from orinoco.discord import worker

    sent = []
    completion_attempts = []
    claims = [{
        "notification_id": 8,
        "discord_user_id": "123456789012345678",
        "discord_delivery_token": "b" * 43,
        "title": "Hosting incident detected",
        "body": "Production Minecraft is not healthy.",
    }]

    def claim(**_kwargs):
        return claims.pop(0) if claims else None

    def complete(_notification_id, _token, *, delivered, **_kwargs):
        completion_attempts.append(delivered)
        if delivered:
            raise sqlite3.OperationalError("temporary database busy")
        return True

    class Recipient:
        async def send(self, content, **_kwargs):
            sent.append(content)

    class Harness:
        async def fetch_user(self, _user_id):
            return Recipient()

    monkeypatch.setattr(worker, "discord_integration_enabled", lambda: True)
    monkeypatch.setattr(
        worker, "get_runtime_setting",
        lambda key: key in {"modules.hosting_support", "modules.hosting_monitoring"},
    )
    monkeypatch.setattr(worker, "claim_discord_hosting_notification", claim)
    monkeypatch.setattr(worker, "discord_hosting_notification_lease_is_current", lambda *a, **k: True)
    monkeypatch.setattr(worker, "complete_discord_hosting_notification_delivery", complete)

    async def stop_after_one_poll(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(worker.asyncio, "sleep", stop_after_one_poll)

    try:
        asyncio.run(worker.OrinocoDiscordClient._hosting_notification_loop(Harness()))
    except asyncio.CancelledError:
        pass

    assert len(sent) == 1
    assert completion_attempts == [True]



def test_discord_worker_revalidates_identity_after_fetch_before_sending(monkeypatch):
    import asyncio
    from orinoco.discord import worker

    sent = []
    suppressed = []
    checks = iter((True, False))
    claims = [{
        "notification_id": 9,
        "discord_user_id": "123456789012345678",
        "discord_delivery_token": "c" * 43,
        "title": "Hosting incident detected",
        "body": "Production Minecraft is not healthy.",
    }]

    def claim(**_kwargs):
        return claims.pop(0) if claims else None

    class Recipient:
        async def send(self, content, **_kwargs):
            sent.append(content)

    class Harness:
        async def fetch_user(self, _user_id):
            return Recipient()

    monkeypatch.setattr(worker, "discord_integration_enabled", lambda: True)
    monkeypatch.setattr(
        worker, "get_runtime_setting",
        lambda key: key in {"modules.hosting_support", "modules.hosting_monitoring"},
    )
    monkeypatch.setattr(worker, "claim_discord_hosting_notification", claim)
    monkeypatch.setattr(
        worker, "discord_hosting_notification_lease_is_current",
        lambda *a, **k: next(checks),
    )
    monkeypatch.setattr(
        worker, "suppress_discord_hosting_notification_delivery",
        lambda notification_id, token, **kwargs: suppressed.append((notification_id, token)) or True,
    )

    async def stop_after_one_poll(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(worker.asyncio, "sleep", stop_after_one_poll)

    try:
        asyncio.run(worker.OrinocoDiscordClient._hosting_notification_loop(Harness()))
    except asyncio.CancelledError:
        pass

    assert sent == []
    assert suppressed == [(9, "c" * 43)]



def test_expired_discord_delivery_lease_cannot_be_revalidated_or_completed(tmp_path):
    database, _user_id = _notification_database(tmp_path)
    notification = claim_discord_hosting_notification(database_path=database)
    assert notification is not None
    notification_id = int(notification["notification_id"])
    token = str(notification["discord_delivery_token"])

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE hosting_monitoring_notifications "
            "SET discord_delivery_lease_until = '2000-01-01T00:00:00+00:00' "
            "WHERE notification_id = ?",
            (notification_id,),
        )

    assert not discord_hosting_notification_lease_is_current(
        notification_id, token, database_path=database,
    )
    assert not suppress_discord_hosting_notification_delivery(
        notification_id, token, database_path=database,
    )
    retry = claim_discord_hosting_notification(database_path=database)
    assert retry is not None
    assert retry["notification_id"] == notification_id
    assert retry["discord_delivery_token"] != token
    assert not complete_discord_hosting_notification_delivery(
        notification_id, token, delivered=True, database_path=database,
    )



def test_discord_notification_publisher_starts_and_stops_with_client(monkeypatch):
    import asyncio
    import pytest

    pytest.importorskip("discord")
    from orinoco.discord import worker

    async def scenario():
        monkeypatch.setattr(worker, "list_discord_channel_policies", lambda **_kwargs: [])
        settings = {
            "discord.dm_support_enabled": False,
            "discord.status_posts_enabled": False,
            "discord.user_rate_limit": 5,
            "discord.channel_rate_limit": 5,
            "discord.ack_delay_seconds": 0.0,
            "discord.ack_processing_message": "processing",
            "discord.ack_queued_message": "queued",
            "discord.ack_error_message": "error",
            "discord.reassurance_enabled": False,
            "discord.reassurance_delay_seconds": 30.0,
            "discord.reassurance_message_en": "still working",
            "discord.reassurance_message_cy": "dal yn gweithio",
        }
        monkeypatch.setattr(worker, "get_runtime_setting", lambda key: settings[key])
        monkeypatch.setattr(worker, "register_server_manager", lambda _client: None)

        async def idle():
            await asyncio.Event().wait()

        monkeypatch.setattr(worker.OrinocoDiscordClient, "_queue_worker", lambda _self: idle())
        monkeypatch.setattr(worker.OrinocoDiscordClient, "_heartbeat_loop", lambda _self: idle())
        monkeypatch.setattr(worker.OrinocoDiscordClient, "_hosting_notification_loop", lambda _self: idle())
        monkeypatch.setattr(worker.OrinocoDiscordClient, "_discord_server_status_loop", lambda _self: idle())
        monkeypatch.setattr(worker.OrinocoDiscordClient, "_register_commands", lambda _self: None)

        async def sync():
            return None

        monkeypatch.setattr(worker.discord.Client, "close", lambda _self: asyncio.sleep(0))
        client = worker.OrinocoDiscordClient()
        monkeypatch.setattr(client.tree, "sync", sync)

        await client.setup_hook()
        assert client.notification_task is not None
        assert not client.notification_task.done()
        assert client.status_post_task is not None
        assert not client.status_post_task.done()

        notification_task = client.notification_task
        status_post_task = client.status_post_task
        heartbeat_task = client.heartbeat_task
        queue_task = client.worker_task
        await client.close()

        assert notification_task.cancelled()
        assert status_post_task.cancelled()
        assert heartbeat_task.cancelled()
        assert queue_task.cancelled()
        assert client.notification_task is None
        assert client.status_post_task is None
        assert client.heartbeat_task is None
        assert client.worker_task is None

    asyncio.run(scenario())



def test_discord_status_post_setup_and_opt_out_commands_are_registered(monkeypatch):
    import pytest

    pytest.importorskip("discord")
    from orinoco.discord import worker

    settings = {
        "discord.dm_support_enabled": False,
        "discord.user_rate_limit": 5,
        "discord.channel_rate_limit": 5,
        "discord.ack_delay_seconds": 0.0,
        "discord.ack_processing_message": "processing",
        "discord.ack_queued_message": "queued",
        "discord.ack_error_message": "error",
        "discord.reassurance_enabled": False,
        "discord.reassurance_delay_seconds": 30,
        "discord.reassurance_message_en": "still working",
        "discord.reassurance_message_cy": "dal yn gweithio",
    }
    monkeypatch.setattr(worker, "list_discord_channel_policies", lambda **_kwargs: [])
    monkeypatch.setattr(worker, "get_runtime_setting", lambda key: settings[key])
    client = worker.OrinocoDiscordClient()
    client._register_commands()

    assert client.tree.get_command("status_post") is not None
    assert client.tree.get_command("status_post_off") is not None
