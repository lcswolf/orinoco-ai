"""Tests for confirmed, customer-owned Discord power actions."""

import asyncio
import re

from cryptography.fernet import Fernet

from orinoco.actions.audit import list_action_events
from orinoco.db import (
    create_user,
    initialise_database,
    save_hosting_client_credential,
)
from orinoco.hosting import actions
from orinoco.hosting.credentials import encrypt_client_token
from orinoco.runtime_settings import load_runtime_settings, reset_runtime_settings


def _setup_customer(tmp_path, monkeypatch, *, enabled=True):
    database = tmp_path / "customer-power.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_ACTION_LOG_PATH", str(tmp_path / "logs" / "actions.jsonl"))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ORINOCO_DISCORD_DM_SUPPORT_ENABLED", "true")
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv("ORINOCO_HOSTING_CUSTOMER_POWER_ACTIONS", "true" if enabled else "false")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode())
    initialise_database(database)
    reset_runtime_settings()
    load_runtime_settings(database_path=database)
    user = create_user("powercustomer", "a-long-test-password-123", database_path=database)
    encrypted = encrypt_client_token("ptlc_test_customer_key")
    save_hosting_client_credential(
        user.id, "https://panel.example.test", encrypted, database_path=database
    )
    return database, user


async def _servers(_origin, _token):
    return [
        {"identifier": "serverabc123", "name": "Survival World", "node": "node-a", "limits": {}}
    ]


async def _permissions(_origin, _token, identifier):
    assert identifier == "serverabc123"
    return frozenset({"control.start", "control.stop", "control.restart"})


def _request(database, user):
    return asyncio.run(
        actions.handle_discord_power_action(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message="Please restart my Survival World server",
            is_dm=True,
            database_path=database,
        )
    )


def test_power_action_requires_explicit_admin_enablement(tmp_path, monkeypatch):
    database, user = _setup_customer(tmp_path, monkeypatch, enabled=False)
    reply = _request(database, user)
    events = list_action_events(actor_user_id=user.id, database_path=database)

    assert "disabled by the Cymru Hosting administrator" in reply
    assert events[0]["status"] == "unavailable"
    assert events[0]["error_code"] == "power_action_unavailable"


def test_power_action_request_creates_exact_owner_scoped_confirmation(
    tmp_path, monkeypatch
):
    database, user = _setup_customer(tmp_path, monkeypatch)
    monkeypatch.setattr(actions, "list_accessible_servers", _servers)
    monkeypatch.setattr(actions, "get_server_permissions", _permissions)

    reply = _request(database, user)
    approval_match = re.search(r"confirm ([a-f0-9]{32})", reply)
    assert approval_match is not None
    assert "restart Survival World" in reply
    assert "five minutes" in reply

    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert [event["status"] for event in events] == [
        "awaiting_confirmation", "requested"
    ]
    assert events[0]["confirmation_state"] == "pending"
    assert events[0]["server_identifier"] == "serverabc123"


def test_confirmed_power_action_executes_once_and_verifies_separate_status(
    tmp_path, monkeypatch
):
    database, user = _setup_customer(tmp_path, monkeypatch)
    monkeypatch.setattr(actions, "list_accessible_servers", _servers)
    monkeypatch.setattr(actions, "get_server_permissions", _permissions)
    async def linked_user(*_args):
        return user.id

    monkeypatch.setattr(actions, "_linked_user", linked_user)

    reply = _request(database, user)
    approval_id = re.search(r"confirm ([a-f0-9]{32})", reply).group(1)
    states = iter(["running", "starting"])

    async def resources(_origin, _token, identifier):
        assert identifier == "serverabc123"
        return {"current_state": next(states), "resources": {}}

    sent = []

    async def send(_origin, _token, identifier, signal):
        sent.append((identifier, signal))

    monkeypatch.setattr(actions, "get_server_resources", resources)
    monkeypatch.setattr(actions, "send_server_power_signal", send)

    confirmation = asyncio.run(
        actions.handle_discord_power_action(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message=f"confirm {approval_id}",
            is_dm=True,
            database_path=database,
        )
    )
    replay = asyncio.run(
        actions.handle_discord_power_action(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message=f"confirm {approval_id}",
            is_dm=True,
            database_path=database,
        )
    )

    assert sent == [("serverabc123", "restart")]
    assert "follow-up status check observed starting" in confirmation
    assert "consumed" in replay
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert [event["status"] for event in events] == [
        "succeeded", "executing", "awaiting_confirmation", "requested"
    ]
    assert events[0]["verification_status"] == "verified"


def test_customer_can_cancel_pending_power_action_without_provider_write(
    tmp_path, monkeypatch
):
    database, user = _setup_customer(tmp_path, monkeypatch)
    monkeypatch.setattr(actions, "list_accessible_servers", _servers)
    monkeypatch.setattr(actions, "get_server_permissions", _permissions)
    reply = _request(database, user)
    approval_id = re.search(r"confirm ([a-f0-9]{32})", reply).group(1)

    cancelled = asyncio.run(
        actions.handle_discord_power_action(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message=f"cancel {approval_id}",
            is_dm=True,
            database_path=database,
        )
    )

    assert "Cancelled" in cancelled
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert events[0]["status"] == "cancelled"
    assert events[0]["confirmation_state"] == "declined"


def test_power_action_in_shared_channel_is_redirected_to_dm(tmp_path, monkeypatch):
    database, user = _setup_customer(tmp_path, monkeypatch)
    reply = asyncio.run(
        actions.handle_discord_power_action(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message="restart my server",
            is_dm=False,
            database_path=database,
        )
    )
    assert "private DM" in reply
    assert list_action_events(actor_user_id=user.id, database_path=database) == []


def test_unlinked_customer_cannot_request_or_confirm_power_action(tmp_path, monkeypatch):
    database, _user = _setup_customer(tmp_path, monkeypatch)
    reply = asyncio.run(
        actions.handle_discord_power_action(
            user_id=None,
            discord_user_id="123456789012345678",
            message="restart my server",
            is_dm=True,
            database_path=database,
        )
    )
    assert "/link" in reply
    assert list_action_events(database_path=database) == []


def test_ambiguous_server_requires_the_customer_to_repeat_with_an_exact_identifier(
    tmp_path, monkeypatch
):
    database, user = _setup_customer(tmp_path, monkeypatch)

    async def multiple_servers(_origin, _token):
        return [
            {"identifier": "serverabc123", "name": "Survival World"},
            {"identifier": "serverdef456", "name": "Creative World"},
        ]

    async def unexpected_permissions(*_args):
        raise AssertionError("No server should be selected until the customer clarifies.")

    monkeypatch.setattr(actions, "list_accessible_servers", multiple_servers)
    monkeypatch.setattr(actions, "get_server_permissions", unexpected_permissions)
    reply = asyncio.run(
        actions.handle_discord_power_action(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message="restart my server",
            is_dm=True,
            database_path=database,
        )
    )

    assert "repeat your request" in reply
    assert "serverabc123" in reply and "serverdef456" in reply
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert len(events) == 2
    assert all(event["status"] == "requested" for event in events)
    assert events[0]["result_summary"] == "Waiting for the customer to identify one server."


def test_missing_per_server_permission_prevents_confirmation_request(
    tmp_path, monkeypatch
):
    database, user = _setup_customer(tmp_path, monkeypatch)
    monkeypatch.setattr(actions, "list_accessible_servers", _servers)

    async def no_permissions(*_args):
        return frozenset({"file.read"})

    monkeypatch.setattr(actions, "get_server_permissions", no_permissions)
    reply = _request(database, user)
    events = list_action_events(actor_user_id=user.id, database_path=database)

    assert "doesn't have the required permission" in reply
    assert events[0]["status"] == "unavailable"
    assert events[0]["error_code"] == "provider_permission_denied"


def test_duplicate_power_request_reuses_existing_pending_confirmation(tmp_path, monkeypatch):
    database, user = _setup_customer(tmp_path, monkeypatch)
    monkeypatch.setattr(actions, "list_accessible_servers", _servers)
    monkeypatch.setattr(actions, "get_server_permissions", _permissions)

    first = _request(database, user)
    second = _request(database, user)
    first_id = re.search(r"confirm ([a-f0-9]{32})", first).group(1)
    second_id = re.search(r"confirm ([a-f0-9]{32})", second).group(1)

    assert first_id == second_id
    assert "already a pending restart request" in second
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert [event["status"] for event in events] == [
        "cancelled", "requested", "awaiting_confirmation", "requested"
    ]
    assert events[0]["error_code"] == "duplicate_pending_action"
