"""Tests for Discord's read-only customer-scoped hosting context."""

import asyncio

from cryptography.fernet import Fernet

from orinoco.db import create_user, initialise_database, save_hosting_client_credential
from orinoco.hosting.credentials import encrypt_client_token
from orinoco.hosting.chat_reference import (
    build_pterodactyl_chat_reference,
    is_pterodactyl_question,
)


def _connected_user(database, username, token):
    user = create_user(username, "a-long-test-password-123", database_path=database)
    save_hosting_client_credential(
        user.id,
        "https://panel.example.test",
        encrypt_client_token(token),
        database_path=database,
    )
    return user


def test_detector_only_routes_likely_hosting_questions():
    assert is_pterodactyl_question("Is my Minecraft server online?")
    assert is_pterodactyl_question("Is my Minecraft Alpha online?")
    assert is_pterodactyl_question("Show my Pterodactyl servers")
    assert is_pterodactyl_question("Check my server")
    assert not is_pterodactyl_question("How was your day?")
    assert not is_pterodactyl_question("Can you explain recursion?")


def test_unlinked_account_gets_connection_guidance(tmp_path, monkeypatch):
    database = tmp_path / "hosting-chat.sqlite3"
    initialise_database(database)
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    user = create_user("hostingchatnone", "a-long-test-password-123", database_path=database)

    result = asyncio.run(
        build_pterodactyl_chat_reference(
            user_id=user.id,
            message="Is my server online?",
            database_path=database,
        )
    )
    assert result is not None
    assert "has not connected" in result
    assert "Discord" in result


def test_customer_context_only_contains_that_accounts_servers(tmp_path, monkeypatch):
    from orinoco.hosting import chat_reference

    database = tmp_path / "hosting-chat-isolation.sqlite3"
    initialise_database(database)
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")

    first = _connected_user(database, "hostingchatfirst", "customer-token-alpha")
    second = _connected_user(database, "hostingchatsecond", "customer-token-beta")

    async def list_servers(_origin, token):
        if token == "customer-token-alpha":
            return [{"identifier": "alpha123", "name": "Minecraft Alpha", "limits": {"memory": 2048}}]
        if token == "customer-token-beta":
            return [{"identifier": "beta456", "name": "Valheim Beta", "limits": {"memory": 4096}}]
        raise AssertionError("Unexpected customer credential")

    async def get_resources(_origin, token, identifier):
        assert token == "customer-token-alpha"
        assert identifier == "alpha123"
        return {"current_state": "running", "resources": {"cpu_absolute": 8.5}}

    monkeypatch.setattr(chat_reference, "list_accessible_servers", list_servers)
    monkeypatch.setattr(chat_reference, "get_server_resources", get_resources)

    first_result = asyncio.run(
        build_pterodactyl_chat_reference(
            user_id=first.id,
            message="Is my Minecraft Alpha online and what is its CPU?",
            database_path=database,
        )
    )
    second_result = asyncio.run(
        build_pterodactyl_chat_reference(
            user_id=second.id,
            message="List my servers",
            database_path=database,
        )
    )

    assert first_result is not None and "Minecraft Alpha" in first_result
    assert "alpha123" in first_result and "running" in first_result
    assert "Valheim Beta" not in first_result
    assert second_result is not None and "Valheim Beta" in second_result
    assert "Minecraft Alpha" not in second_result
    assert "beta456" in second_result


def test_ambiguous_server_question_does_not_guess_or_fetch_resources(tmp_path, monkeypatch):
    from orinoco.hosting import chat_reference

    database = tmp_path / "hosting-chat-ambiguous.sqlite3"
    initialise_database(database)
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode())
    user = _connected_user(database, "hostingchatambig", "customer-token")

    async def list_servers(_origin, _token):
        return [
            {"identifier": "one123", "name": "Minecraft One", "limits": {}},
            {"identifier": "two456", "name": "Minecraft Two", "limits": {}},
        ]

    async def unexpected_resources(*_args):
        raise AssertionError("Must not guess which server the customer meant")

    monkeypatch.setattr(chat_reference, "list_accessible_servers", list_servers)
    monkeypatch.setattr(chat_reference, "get_server_resources", unexpected_resources)

    result = asyncio.run(
        build_pterodactyl_chat_reference(
            user_id=user.id,
            message="Is my Minecraft server online?",
            database_path=database,
        )
    )
    assert result is not None
    assert "Minecraft One" in result and "Minecraft Two" in result
    assert "do not guess" in result



def test_disabled_hosting_module_does_not_query_panel(tmp_path, monkeypatch):
    from orinoco.hosting import chat_reference

    database = tmp_path / "hosting-chat-disabled.sqlite3"
    initialise_database(database)
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "false")

    async def unexpected_servers(*_args):
        raise AssertionError("Disabled module must not query the Panel")

    monkeypatch.setattr(chat_reference, "list_accessible_servers", unexpected_servers)
    user = create_user("hostingchatdisabled", "a-long-test-password-123", database_path=database)
    result = asyncio.run(
        build_pterodactyl_chat_reference(
            user_id=user.id,
            message="Is my server online?",
            database_path=database,
        )
    )
    assert result is not None and "disabled" in result
