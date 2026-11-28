"""Tests for Discord account linking, channel policies and default-deny behaviour."""

import hashlib
import sqlite3

import pytest
from fastapi.testclient import TestClient

from orinoco.db import (
    DiscordLinkError,
    consume_discord_link_code,
    create_discord_link_code,
    create_user,
    get_discord_channel_policy,
    get_discord_linked_user_id,
    initialise_database,
    is_discord_account_linked,
    set_discord_channel_policy,
    unlink_discord_account,
)
from orinoco.main import app


def csrf(client):
    return client.get("/api/auth/csrf").json()["csrf_token"]


def sign_in(client, username, password):
    token = csrf(client)
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": token},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_discord_link_code_is_hashed_single_use_and_revocable(tmp_path, monkeypatch):
    database = tmp_path / "discord.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_DISCORD", "true")
    monkeypatch.setenv("DISCORD_TOKEN", "test-token-not-real")
    initialise_database(database)
    user = create_user("discorduser", "a-long-test-password-123", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "discorduser", "a-long-test-password-123")
        response = client.post(
            "/api/discord/link-code",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert response.status_code == 200
        code = response.json()["code"]
        code_hash = hashlib.sha256(code.encode()).hexdigest()

        with sqlite3.connect(database) as connection:
            rows = connection.execute(
                "SELECT code_hash FROM discord_link_codes WHERE user_id = ?",
                (user.id,),
            ).fetchall()
        assert rows == [(code_hash,)]
        assert code not in str(rows)

        linked_user = consume_discord_link_code(
            code_hash,
            "123456789012345678",
            database_path=database,
        )
        assert linked_user == user.id
        assert get_discord_linked_user_id(
            "123456789012345678",
            database_path=database,
        ) == user.id
        assert client.get("/api/discord/status").json()["linked"] is True

        with pytest.raises(DiscordLinkError, match="invalid or expired"):
            consume_discord_link_code(
                code_hash,
                "123456789012345678",
                database_path=database,
            )

        unlinked = client.post(
            "/api/discord/unlink",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert unlinked.status_code == 200
        assert unlinked.json() == {"unlinked": True}
        assert is_discord_account_linked(user.id, database_path=database) is False


def test_discord_link_code_expiry_and_unique_identity(tmp_path):
    from datetime import UTC, datetime, timedelta

    database = tmp_path / "discord-expiry.sqlite3"
    initialise_database(database)
    first = create_user("discordfirst", "a-long-test-password-123", database_path=database)
    second = create_user("discordsecond", "another-long-password-456", database_path=database)
    expired_hash = hashlib.sha256(b"expired").hexdigest()
    create_discord_link_code(
        first.id,
        expired_hash,
        (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
        database_path=database,
    )
    with pytest.raises(DiscordLinkError, match="invalid or expired"):
        consume_discord_link_code(expired_hash, "123456789012345678", database_path=database)

    first_hash = hashlib.sha256(b"first-code").hexdigest()
    second_hash = hashlib.sha256(b"second-code").hexdigest()
    expiry = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    create_discord_link_code(first.id, first_hash, expiry, database_path=database)
    create_discord_link_code(second.id, second_hash, expiry, database_path=database)
    consume_discord_link_code(first_hash, "123456789012345678", database_path=database)
    with pytest.raises(DiscordLinkError, match="already linked"):
        consume_discord_link_code(second_hash, "123456789012345678", database_path=database)
    # A failed collision rolls back consumption; the second account can link a different ID.
    assert consume_discord_link_code(second_hash, "223456789012345678", database_path=database) == second.id


def test_discord_channel_policy_is_default_deny_and_admin_managed(tmp_path, monkeypatch):
    database = tmp_path / "discord-policy.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user(
        "discordadmin",
        "a-long-test-password-123",
        role="admin",
        database_path=database,
    )
    assert get_discord_channel_policy(
        "123456789012345678",
        "223456789012345678",
        database_path=database,
    ) is None

    policy = set_discord_channel_policy(
        "123456789012345678",
        "223456789012345678",
        enabled=True,
        mode="natural",
        updated_by_user_id=admin.id,
        database_path=database,
    )
    assert policy["enabled"] is True
    assert policy["mode"] == "natural"
    assert get_discord_channel_policy(
        "123456789012345678",
        "223456789012345678",
        database_path=database,
    )["mode"] == "natural"
    assert unlink_discord_account(admin.id, database_path=database) is False


def test_discord_linking_is_disabled_without_explicit_enable_and_token(tmp_path, monkeypatch):
    database = tmp_path / "discord-disabled.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_DISCORD", "false")
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    initialise_database(database)
    create_user("discorddisabled", "a-long-test-password-123", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "discorddisabled", "a-long-test-password-123")
        response = client.post(
            "/api/discord/link-code",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert response.status_code == 503
        assert client.get("/api/discord/status").json()["enabled"] is False


def test_discord_channel_policy_api_is_admin_only_and_csrf_protected(tmp_path, monkeypatch):
    database = tmp_path / "discord-admin-api.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("discordregular", "a-long-test-password-123", database_path=database)
    create_user(
        "discordadminapi",
        "another-long-password-456",
        role="admin",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as regular:
        sign_in(regular, "discordregular", "a-long-test-password-123")
        denied = regular.get("/api/discord/admin/channels")
        assert denied.status_code == 403

    with TestClient(app, base_url="https://testserver") as admin:
        sign_in(admin, "discordadminapi", "another-long-password-456")
        payload = {
            "guild_id": "123456789012345678",
            "channel_id": "223456789012345678",
            "enabled": True,
            "mode": "mention_only",
        }
        missing_csrf = admin.put("/api/discord/admin/channels", json=payload)
        assert missing_csrf.status_code == 403
        saved = admin.put(
            "/api/discord/admin/channels",
            headers={"X-CSRF-Token": csrf(admin)},
            json=payload,
        )
        assert saved.status_code == 200
        assert saved.json()["channel"]["mode"] == "mention_only"
        listing = admin.get("/api/discord/admin/channels").json()["channels"]
        assert len(listing) == 1
        assert listing[0]["enabled"] is True
