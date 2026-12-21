"""Tests for the fail-closed cross-surface Game Panel identity bridge."""

import asyncio

import pytest

from orinoco.db import (
    create_user,
    get_or_create_discord_guest_user_id,
    initialise_database,
    save_discord_panel_account,
    save_hosting_client_credential,
)
from orinoco.hosting import identity_bridge


PANEL_ORIGIN = "https://panel.example.test"


def _seed_linked_accounts(database, *, web_origin=PANEL_ORIGIN):
    discord_id = "123456789012345678"
    guest_user_id = get_or_create_discord_guest_user_id(discord_id, database_path=database)
    save_discord_panel_account(
        discord_id,
        "101",
        "panelowner",
        PANEL_ORIGIN,
        "encrypted-discord-token",
        database_path=database,
    )
    web_user = create_user(
        "webcustomer", "a-long-test-password-123", database_path=database
    )
    save_hosting_client_credential(
        web_user.id,
        web_origin,
        "encrypted-web-token",
        database_path=database,
    )
    return discord_id, guest_user_id, web_user.id


def _mock_verified_panel(
    monkeypatch,
    *,
    customer_account_id="101",
    discord_account_id="101",
    owner=True,
    servers=None,
):
    async def account(_origin, token):
        account_id = (
            customer_account_id
            if token == "ptlc-web-token"
            else discord_account_id
        )
        return {"id": account_id, "username": "panelowner"}

    async def server_list(_origin, _token):
        return servers if servers is not None else [
            {"identifier": "srv123", "is_server_owner": owner}
        ]

    def decrypt(value):
        return {
            "encrypted-web-token": "ptlc-web-token",
            "encrypted-discord-token": "ptlc-discord-token",
        }[value]

    monkeypatch.setattr(identity_bridge, "configured_panel_origin", lambda: PANEL_ORIGIN)
    monkeypatch.setattr(identity_bridge, "decrypt_client_token", decrypt)
    monkeypatch.setattr(identity_bridge, "get_client_account", account)
    monkeypatch.setattr(identity_bridge, "list_accessible_servers", server_list)


def test_bridge_resolves_only_after_both_panel_credentials_and_owner_are_verified(
    tmp_path, monkeypatch
):
    database = tmp_path / "identity-bridge.sqlite3"
    initialise_database(database)
    discord_id, _guest_user_id, web_user_id = _seed_linked_accounts(database)
    _mock_verified_panel(monkeypatch)

    resolved = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, "srv123", database_path=database
        )
    )
    assert resolved == discord_id


@pytest.mark.parametrize("server_id", ["../other", "", "bad server", "x" * 65])
def test_bridge_rejects_invalid_server_identifiers(tmp_path, monkeypatch, server_id):
    database = tmp_path / "identity-bridge-invalid-server.sqlite3"
    initialise_database(database)
    _discord_id, _guest_user_id, web_user_id = _seed_linked_accounts(database)
    _mock_verified_panel(monkeypatch)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, server_id, database_path=database
        )
    )
    assert result is None


def test_bridge_rejects_web_credential_for_different_panel_origin(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-origin.sqlite3"
    initialise_database(database)
    _discord_id, _guest_user_id, web_user_id = _seed_linked_accounts(
        database, web_origin="https://other-panel.example.test"
    )
    _mock_verified_panel(monkeypatch)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, "srv123", database_path=database
        )
    )
    assert result is None


def test_bridge_rejects_customer_panel_account_mismatch(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-customer-account.sqlite3"
    initialise_database(database)
    _discord_id, _guest_user_id, web_user_id = _seed_linked_accounts(database)
    _mock_verified_panel(monkeypatch, customer_account_id="999")

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, "srv123", database_path=database
        )
    )
    assert result is None


def test_bridge_rejects_discord_panel_account_mismatch(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-discord-account.sqlite3"
    initialise_database(database)
    _discord_id, _guest_user_id, web_user_id = _seed_linked_accounts(database)
    _mock_verified_panel(monkeypatch, discord_account_id="999")

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, "srv123", database_path=database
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
    _discord_id, _guest_user_id, web_user_id = _seed_linked_accounts(database)
    _mock_verified_panel(monkeypatch, servers=servers)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, "srv123", database_path=database
        )
    )
    assert result is None


def test_bridge_rejects_inactive_discord_identity(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-inactive.sqlite3"
    initialise_database(database)
    _discord_id, guest_user_id, web_user_id = _seed_linked_accounts(database)
    import sqlite3

    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE users SET active = 0 WHERE id = ?", (guest_user_id,))
    _mock_verified_panel(monkeypatch)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, "srv123", database_path=database
        )
    )
    assert result is None


def test_bridge_fails_closed_when_live_panel_verification_errors(tmp_path, monkeypatch):
    database = tmp_path / "identity-bridge-error.sqlite3"
    initialise_database(database)
    _discord_id, _guest_user_id, web_user_id = _seed_linked_accounts(database)

    def decrypt(value):
        return "ptlc-web-token" if value == "encrypted-web-token" else "ptlc-discord-token"

    async def unavailable(*_args, **_kwargs):
        raise RuntimeError("sensitive provider detail")

    monkeypatch.setattr(identity_bridge, "configured_panel_origin", lambda: PANEL_ORIGIN)
    monkeypatch.setattr(identity_bridge, "decrypt_client_token", decrypt)
    monkeypatch.setattr(identity_bridge, "get_client_account", unavailable)

    result = asyncio.run(
        identity_bridge.resolve_verified_discord_server_owner(
            web_user_id, "srv123", database_path=database
        )
    )
    assert result is None
