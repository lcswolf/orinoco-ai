"""Tests for the fail-closed cross-surface Game Panel identity bridge."""

import asyncio

import pytest

from orinoco.db import (
    get_or_create_discord_guest_user_id,
    initialise_database,
    save_discord_panel_account,
)
from orinoco.hosting import identity_bridge


def _linked_discord_owner(database):
    discord_id = "123456789012345678"
    get_or_create_discord_guest_user_id(discord_id, database_path=database)
    save_discord_panel_account(
        discord_id,
        "101",
        "panelowner",
        "https://panel.example.test",
        "encrypted-discord-token",
        database_path=database,
    )
    return discord_id


def _mock_verified_panel(monkeypatch, *, account_id="101", owner=True, servers=None):
    async def account(_origin, _token):
        return {"id": account_id, "username": "panelowner"}

    async def server_list(_origin, _token):
        return servers if servers is not None else [
            {"identifier": "srv123", "is_server_owner": owner}
        ]

    monkeypatch.setattr(identity_bridge, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(identity_bridge, "decrypt_client_token", lambda _value: "ptlc-fresh-token")
    monkeypatch.setattr(identity_bridge, "get_client_account", account)
    monkeypatch.setattr(identity_bridge, "list_accessible_servers", server_list)


def test_bridge_resolves_only_exact_panel_account_and_verified_server_owner(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge.sqlite3"
    initialise_database(database)
    discord_id = _linked_discord_owner(database)
    _mock_verified_panel(monkeypatch)

    resolved = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            "https://panel.example.test", "101", "srv123",
            database_path=database,
        )
    )
    assert resolved == discord_id


@pytest.mark.parametrize(
    ("origin", "account_id", "server_id"),
    [
        ("http://panel.example.test", "101", "srv123"),
        ("https://panel.example.test", "102", "srv123"),
        ("https://panel.example.test", "101", "../other"),
    ],
)
def test_bridge_rejects_invalid_or_nonmatching_identity_inputs(
    tmp_path, monkeypatch, origin, account_id, server_id
):
    database = tmp_path / "identity-bridge-invalid.sqlite3"
    initialise_database(database)
    _linked_discord_owner(database)
    _mock_verified_panel(monkeypatch)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            origin, account_id, server_id, database_path=database
        )
    )
    assert result is None


def test_bridge_rejects_wrong_panel_origin(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-origin.sqlite3"
    initialise_database(database)
    _linked_discord_owner(database)
    _mock_verified_panel(monkeypatch)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            "https://other-panel.example.test", "101", "srv123",
            database_path=database,
        )
    )
    assert result is None


def test_bridge_rejects_panel_account_mismatch(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-account.sqlite3"
    initialise_database(database)
    _linked_discord_owner(database)
    _mock_verified_panel(monkeypatch, account_id="999")

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            "https://panel.example.test", "101", "srv123",
            database_path=database,
        )
    )
    assert result is None


@pytest.mark.parametrize(
    "servers",
    [
        [],
        [{"identifier": "srv123", "is_server_owner": False}],
        [
            {"identifier": "srv123", "is_server_owner": True},
            {"identifier": "srv123", "is_server_owner": True},
        ],
    ],
)
def test_bridge_rejects_missing_nonowner_or_ambiguous_server(
    tmp_path, monkeypatch, servers
):
    database = tmp_path / "identity-bridge-server.sqlite3"
    initialise_database(database)
    _linked_discord_owner(database)
    _mock_verified_panel(monkeypatch, servers=servers)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            "https://panel.example.test", "101", "srv123",
            database_path=database,
        )
    )
    assert result is None


def test_bridge_rejects_inactive_discord_identity(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-inactive.sqlite3"
    initialise_database(database)
    discord_id = _linked_discord_owner(database)
    from orinoco.db import get_discord_panel_customer_user_id

    guest_user_id = get_discord_panel_customer_user_id(discord_id, database_path=database)
    assert guest_user_id is not None
    import sqlite3

    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE users SET active = 0 WHERE id = ?", (guest_user_id,))
    _mock_verified_panel(monkeypatch)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            "https://panel.example.test", "101", "srv123",
            database_path=database,
        )
    )
    assert result is None


def test_bridge_fails_closed_when_panel_verification_errors(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-error.sqlite3"
    initialise_database(database)
    _linked_discord_owner(database)

    async def unavailable(*_args, **_kwargs):
        raise RuntimeError("sensitive provider detail")

    monkeypatch.setattr(identity_bridge, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(identity_bridge, "decrypt_client_token", lambda _value: "ptlc-fresh-token")
    monkeypatch.setattr(identity_bridge, "get_client_account", unavailable)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            "https://panel.example.test", "101", "srv123",
            database_path=database,
        )
    )
    assert result is None
