"""Tests for the gated, customer-owned Pterodactyl power workflow."""

import pytest
from cryptography.fernet import Fernet

from orinoco.db import (
    create_user,
    get_hosting_client_credential,
    initialise_database,
    save_hosting_client_credential,
)
from orinoco.hosting.credentials import encrypt_client_token
from orinoco.runtime_settings import load_runtime_settings, reset_runtime_settings


@pytest.fixture
def power_environment(tmp_path, monkeypatch):
    database = tmp_path / "power-actions.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_DISCORD", "true")
    monkeypatch.setenv("ORINOCO_DISCORD_DM_SUPPORT_ENABLED", "true")
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv("ORINOCO_HOSTING_POWER_ACTIONS_ENABLED", "true")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode())
    initialise_database(database)
    reset_runtime_settings()
    load_runtime_settings(database_path=database)
    user = create_user("powercustomer", "a-long-test-password-123", database_path=database)
    encrypted = encrypt_client_token("ptlc_customer_secret_key_value")
    save_hosting_client_credential(
        user.id, "https://panel.example.test", encrypted, database_path=database
    )
    yield database, user
    reset_runtime_settings()


def test_power_action_parser_accepts_only_explicit_supported_requests():
    from orinoco.hosting.power_actions import is_power_action_candidate, parse_power_action_request

    assert parse_power_action_request("restart my Minecraft server") == "restart"
    assert parse_power_action_request("Could you please stop our server?") == "stop"
    assert parse_power_action_request("Would you please stop my server?") == "stop"
    assert parse_power_action_request("I need you to restart my server") == "restart"
    assert parse_power_action_request("start my server called Survival") == "start"
    assert parse_power_action_request("ailgychwyn fy ngweinydd") == "restart"
    assert parse_power_action_request("wnei di ailgychwyn fy ngweinydd?") == "restart"
    assert parse_power_action_request("alli di ddechrau fy ngweinydd?") == "start"
    assert parse_power_action_request("stopio fy ngweinydd") == "stop"
    assert parse_power_action_request("dechrau fy ngweinydd") == "start"
    assert parse_power_action_request("diffodd fy ngweinydd") == "stop"
    assert parse_power_action_request("kill my server") is None
    # The parser recognises an explicit power verb; the provider-backed selector
    # must still resolve the target to an accessible Panel server before any action.
    assert parse_power_action_request("restart the database") == "restart"
    assert parse_power_action_request("please change my server config") is None
    assert is_power_action_candidate("Could you please restart the server I own?")
    assert is_power_action_candidate("I need you to restart my server")
    assert is_power_action_candidate("wnei di ailgychwyn fy ngweinydd?")
    assert not is_power_action_candidate("How do I restart the server?")


def test_natural_server_name_selects_exact_server_without_server_keyword():
    from orinoco.hosting.power_actions import _select_action_server, parse_power_action_request

    servers = [
        {"identifier": "server001", "name": "Crunchy Join Bot"},
        {"identifier": "server002", "name": "Twitch Bot"},
    ]
    message = "Can you restart Crunchy Join Bot"
    assert parse_power_action_request(message) == "restart"
    assert _select_action_server(message, servers) == servers[0]
    assert _select_action_server("restart Twitch Bot", servers) == servers[1]


def test_unknown_or_ambiguous_natural_server_target_never_guesses():
    from orinoco.hosting.power_actions import _select_action_server

    servers = [
        {"identifier": "server001", "name": "Crunchy Join Bot"},
        {"identifier": "server002", "name": "Twitch Bot"},
    ]
    assert _select_action_server("restart Unknown Bot", servers) is None
    assert _select_action_server("restart bot", servers) is None
    assert _select_action_server("restart my server", servers) is None


def test_power_action_request_is_audited_and_waits_for_exact_confirmation(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events
    from orinoco.approvals.store import get_approval_request, ApprovalStatus

    database, user = power_environment
    async def list_servers(_origin, token):
        assert token == "ptlc_customer_secret_key_value"
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.start", "control.stop", "control.restart"],
        }]

    async def resources(_origin, _token, identifier):
        assert identifier == "server001"
        return {"current_state": "running", "resources": {}}

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)

    result = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="restart my server called Survival please",
        database_path=database,
    ))

    assert result["status"] == "awaiting_confirmation"
    assert result["server_name"] == "Survival"
    assert result["signal"] == "restart"
    approval = get_approval_request(result["approval_id"], user.id, database_path=database)
    assert approval is not None
    assert approval.status is ApprovalStatus.PENDING
    assert approval.intent["payload"] == {
        "signal": "restart",
        "action_ref": result["action_ref"],
    }
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert [item["status"] for item in events] == ["awaiting_confirmation", "requested"]
    assert events[0]["approval_id"] == result["approval_id"]
    assert events[1]["approval_id"] is None
    assert all(item["source"] == "discord_dm" for item in events)


def test_confirmed_restart_executes_once_and_verifies_fresh_state(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment
    async def list_servers(_origin, token):
        assert token == "ptlc_customer_secret_key_value"
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.start", "control.stop", "control.restart"],
        }]

    resource_snapshots = [
        {"current_state": "running", "resources": {"uptime": 90000}},
        {"current_state": "running", "resources": {"uptime": 90000}},
        {"current_state": "running", "resources": {"uptime": 1200}},
    ]
    async def resources(_origin, _token, identifier):
        assert identifier == "server001"
        return resource_snapshots.pop(0)

    sent = []
    async def send_signal(_origin, _token, identifier, signal):
        sent.append((identifier, signal))

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)
    monkeypatch.setattr(actions, "send_server_power_signal", send_signal)
    monkeypatch.setattr(actions.asyncio, "sleep", no_wait)

    pending = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="restart my server called Survival",
        database_path=database,
    ))
    completed = asyncio.run(actions.approve_and_execute_power_action(
        approval_id=pending["approval_id"],
        user_id=user.id,
        discord_user_id="123456789012345678",
        database_path=database,
    ))
    assert completed["status"] == "succeeded"
    assert sent == [("server001", "restart")]

    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert [item["status"] for item in events[:2]] == ["succeeded", "executing"]
    assert events[0]["verification_status"] == "verified"

    with pytest.raises(actions.PowerActionError):
        asyncio.run(actions.approve_and_execute_power_action(
            approval_id=pending["approval_id"],
            user_id=user.id,
            discord_user_id="123456789012345678",
            database_path=database,
        ))
    assert sent == [("server001", "restart")]


def test_confirmation_rechecks_provider_permission_before_any_power_call(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment
    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}

    server_lists = [
        [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.restart"],
        }],
        [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.start"],
        }],
    ]
    async def list_servers(_origin, _token):
        return server_lists.pop(0)

    sent = []
    async def send_signal(*args):
        sent.append(args)

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)
    monkeypatch.setattr(actions, "send_server_power_signal", send_signal)

    pending = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="restart my server called Survival",
        database_path=database,
    ))
    result = asyncio.run(actions.approve_and_execute_power_action(
        approval_id=pending["approval_id"],
        user_id=user.id,
        discord_user_id="123456789012345678",
        database_path=database,
    ))
    assert result["status"] == "failed"
    assert sent == []
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert events[0]["error_code"] == "provider_permission_lost"


def test_rejecting_a_power_action_never_calls_provider(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment
    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.stop"],
        }]

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)

    pending = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="stop my server called Survival",
        database_path=database,
    ))
    result = actions.reject_power_action_request(
        approval_id=pending["approval_id"],
        user_id=user.id,
        discord_user_id="123456789012345678",
        database_path=database,
    )
    assert result["status"] == "rejected"
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert events[0]["status"] == "rejected"
    assert events[0]["confirmation_state"] == "declined"


def test_power_request_denies_when_admin_setting_is_disabled(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment
    monkeypatch.setenv("ORINOCO_HOSTING_POWER_ACTIONS_ENABLED", "false")
    reset_runtime_settings()
    load_runtime_settings(database_path=database)

    result = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="restart my server",
        database_path=database,
    ))
    assert result["status"] == "unavailable"
    assert "disabled by the administrator" in result["message"]
    assert list_action_events(actor_user_id=user.id, database_path=database)[0]["status"] == "unavailable"


def test_explicit_unknown_server_name_never_falls_back_to_the_only_server(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment
    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.restart"],
        }]

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    result = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="restart my server called Creative",
        database_path=database,
    ))
    assert result["status"] == "unavailable"
    assert "couldn't identify exactly one" in result["message"]
    assert list_action_events(actor_user_id=user.id, database_path=database)[0]["status"] == "unavailable"


def test_admin_power_policy_change_invalidates_pending_action_approval(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events
    from orinoco.approvals.policy import OperationClass, OperationIntent
    from orinoco.approvals.store import (
        ApprovalStatus, create_approval_request, get_approval_request,
    )
    from orinoco.db import update_application_settings

    database, user = power_environment
    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.restart"],
        }]

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {"uptime": 10000}}

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)
    pending = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="restart my server",
        database_path=database,
    ))
    unrelated = create_approval_request(
        user.id,
        OperationIntent(
            requester_id=str(user.id),
            tenant_id=f"customer-{user.id}",
            provider_id="game_server",
            resource_id="public-endpoint-1",
            operation="game_server.endpoint.approve",
            operation_class=OperationClass.REVERSIBLE,
            required_capability="game_server.endpoint.approve",
            payload={"endpoint_ref": "endpoint-1"},
            policy_version="game-server-endpoint-v1",
        ),
        database_path=database,
    )
    update_application_settings(
        {
            "hosting.customer_power_actions_enabled": False,
            "discord.dm_support_enabled": False,
        },
        database_path=database,
    )
    approval = get_approval_request(pending["approval_id"], user.id, database_path=database)
    assert approval is not None
    assert approval.status is ApprovalStatus.INVALIDATED
    assert actions.reconcile_customer_power_action_history(
        user.id, database_path=database
    ) == 1
    assert list_action_events(actor_user_id=user.id, database_path=database)[0]["status"] == "cancelled"
    unrelated_after = get_approval_request(
        unrelated.approval_id, user.id, database_path=database
    )
    assert unrelated_after is not None
    assert unrelated_after.status is ApprovalStatus.PENDING


def test_discord_panel_unlink_invalidates_pending_power_action_confirmation(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events
    from orinoco.approvals.store import ApprovalStatus, get_approval_request
    from orinoco.db import (
        get_or_create_discord_guest_user_id,
        save_discord_panel_account,
        unlink_discord_panel_account,
    )

    database, _web_user = power_environment
    discord_user_id = "123456789012345678"
    guest_user_id = get_or_create_discord_guest_user_id(
        discord_user_id, database_path=database
    )
    save_discord_panel_account(
        discord_user_id,
        "101",
        "powercustomer",
        "https://panel.example.test",
        encrypt_client_token("ptlc_customer_secret_key_value"),
        database_path=database,
    )

    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.restart"],
        }]

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {"uptime": 10000}}

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)
    pending = asyncio.run(actions.create_power_action_request(
        user_id=guest_user_id,
        discord_user_id=discord_user_id,
        message="restart my server",
        database_path=database,
    ))
    assert unlink_discord_panel_account(
        discord_user_id, "101", database_path=database
    )

    approval = get_approval_request(
        pending["approval_id"], guest_user_id, database_path=database
    )
    assert approval is not None
    assert approval.status is ApprovalStatus.INVALIDATED
    assert actions.reconcile_customer_power_action_history(
        guest_user_id, database_path=database
    ) == 1
    assert list_action_events(actor_user_id=guest_user_id, database_path=database)[0]["status"] == "cancelled"


def test_expired_confirmation_is_reflected_in_customer_action_history(
    power_environment, monkeypatch
):
    import asyncio
    import sqlite3
    from datetime import UTC, datetime, timedelta

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment
    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.restart"],
        }]

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {"uptime": 10000}}

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)
    pending = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="restart my server",
        database_path=database,
    ))
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE approval_requests SET expires_at = ? WHERE approval_id = ?",
            ((datetime.now(UTC) - timedelta(seconds=1)).isoformat(), pending["approval_id"]),
        )

    assert actions.reconcile_customer_power_action_history(
        user.id, database_path=database
    ) == 1
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert events[0]["status"] == "cancelled"
    assert events[0]["error_code"] == "approval_expired"
    assert events[0]["approval_id"] == pending["approval_id"]


def test_start_request_for_already_running_server_is_a_verified_noop(
    power_environment, monkeypatch
):
    import asyncio

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment
    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.start"],
        }]

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)
    result = asyncio.run(actions.create_power_action_request(
        user_id=user.id,
        discord_user_id="123456789012345678",
        message="start my server",
        database_path=database,
    ))
    assert result["status"] == "succeeded"
    assert "already running" in result["message"]
    event = list_action_events(actor_user_id=user.id, database_path=database)[0]
    assert event["status"] == "succeeded"
    assert event["verification_status"] == "verified"


def test_permission_denial_is_reported_without_creating_action_reference(
    power_environment, monkeypatch, caplog
):
    import asyncio
    import logging

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment

    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": [],
            "is_server_owner": False,
            "permission_diagnostics": {
                "meta_present": True,
                "owner_flag_present": True,
                "owner_flag_value": False,
                "user_permissions_present": True,
                "user_permissions_is_list": True,
                "user_permissions_count": 0,
            },
        }]

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    with caplog.at_level(logging.WARNING, logger="orinoco.hosting.power_actions"):
        result = asyncio.run(actions.create_power_action_request(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message="restart my server called Survival",
            database_path=database,
        ))

    assert result["status"] == "unavailable"
    assert "does not have permission" in result["message"]
    assert "UnboundLocalError" not in caplog.text
    assert "Pterodactyl power action denied by server permission check" in caplog.text
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert events[0]["status"] == "unavailable"
    assert events[0]["server_identifier"] == "server001"


def test_restart_verification_timeout_records_diagnostics_without_resending(
    power_environment, monkeypatch, caplog
):
    import asyncio
    import logging

    import orinoco.hosting.power_actions as actions
    from orinoco.actions.audit import list_action_events

    database, user = power_environment

    async def list_servers(_origin, _token):
        return [{
            "identifier": "server001",
            "name": "Survival",
            "permissions": ["control.restart"],
        }]

    calls = 0

    async def resources(_origin, _token, _identifier):
        nonlocal calls
        calls += 1
        # Initial state and every subsequent poll appear running with unchanged
        # uptime: the restart may have been accepted, but cannot be proven.
        return {"current_state": "running", "resources": {"uptime": 90000}}

    sent = []

    async def send_signal(_origin, _token, identifier, signal):
        sent.append((identifier, signal))

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(actions, "list_accessible_servers", list_servers)
    monkeypatch.setattr(actions, "get_server_resources", resources)
    monkeypatch.setattr(actions, "send_server_power_signal", send_signal)
    monkeypatch.setattr(actions.asyncio, "sleep", no_wait)

    with caplog.at_level(logging.WARNING, logger="orinoco.hosting.power_actions"):
        pending = asyncio.run(actions.create_power_action_request(
            user_id=user.id,
            discord_user_id="123456789012345678",
            message="restart my server called Survival",
            database_path=database,
        ))
        completed = asyncio.run(actions.approve_and_execute_power_action(
            approval_id=pending["approval_id"],
            user_id=user.id,
            discord_user_id="123456789012345678",
            database_path=database,
        ))

    assert completed["status"] == "failed"
    assert sent == [("server001", "restart")]
    assert calls == 47  # initial request, pre-action snapshot, plus 45 verification polls
    warning = next(
        record for record in caplog.records
        if record.message == "Pterodactyl power action state verification timed out"
    )
    assert warning.observed_states == ["running"]
    assert warning.poll_errors == 0
    assert warning.initial_uptime == 90000
    assert warning.latest_uptime == 90000
    events = list_action_events(actor_user_id=user.id, database_path=database)
    assert events[0]["verification_status"] == "unverified"
    assert events[0]["error_code"] == "verification_unconfirmed"
