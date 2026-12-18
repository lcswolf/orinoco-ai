"""Tests for the separate, read-only Discord staff server command."""
import asyncio

from orinoco.discord import staff_manager


def _grant(**changes):
    values = {
        "grant_id": "grant-00000000000000000001",
        "discord_user_id": "123456789012345678",
        "tenant_id": "42",
        "role": "staff",
        "scope": "selected",
        "resource_ids": ["server-a"],
        "capabilities": ["server.status", "support.ask"],
        "granted_by_admin_user_id": 1,
        "reason": "Approved staff assignment",
        "created_at": "2026-12-18T00:00:00+00:00",
        "expires_at": None,
        "revoked_at": None,
    }
    values.update(changes)
    return values


def test_staff_server_listing_filters_exact_actor_and_live_server_scope(monkeypatch):
    calls = []
    audit_events = []

    def grants(**kwargs):
        calls.append(kwargs)
        return [
            _grant(),
            _grant(grant_id="grant-00000000000000000002", tenant_id="84",
                   scope="all", resource_ids=[]),
        ]

    async def identity(tenant_id):
        return {"id": tenant_id, "username": "customer" + tenant_id}

    async def servers(tenant_id):
        return ["server-a", "server-b"] if tenant_id == "42" else ["server-c"]

    monkeypatch.setattr(staff_manager, "list_discord_staff_grants", grants)
    monkeypatch.setattr(staff_manager, "get_database_path", lambda: "test.sqlite3")
    monkeypatch.setattr(staff_manager, "record_discord_staff_access_event", lambda **kwargs: audit_events.append(kwargs))
    monkeypatch.setattr(staff_manager, "get_application_user_identity", identity)
    monkeypatch.setattr(staff_manager, "list_application_user_server_identifiers", servers)

    result = asyncio.run(staff_manager.build_staff_server_listing("123456789012345678", "987654321098765432"))

    assert calls == [{
        "discord_user_id": "123456789012345678",
        "include_revoked": False,
        "limit": 500,
        "database_path": "test.sqlite3",
    }]
    assert [event["server_identifier"] for event in audit_events] == ["server-a", "server-c"]
    assert all(event["discord_user_id"] == "123456789012345678" for event in audit_events)
    assert all(event["guild_id"] == "987654321098765432" for event in audit_events)
    assert result == [
        {
            "tenant_id": "42",
            "username": "customer42",
            "servers": ["server-a"],
            "capabilities": ["server.status", "support.ask"],
        },
        {
            "tenant_id": "84",
            "username": "customer84",
            "servers": ["server-c"],
            "capabilities": ["server.status", "support.ask"],
        },
    ]


def test_staff_server_listing_does_not_show_servers_after_tenant_verification_fails(monkeypatch):
    async def identity(_tenant_id):
        return None

    async def unexpected_servers(_tenant_id):
        raise AssertionError("Inventory must not be queried for an unverified account")

    monkeypatch.setattr(
        staff_manager, "list_discord_staff_grants",
        lambda **_kwargs: [_grant()],
    )
    monkeypatch.setattr(staff_manager, "get_database_path", lambda: "test.sqlite3")
    monkeypatch.setattr(staff_manager, "record_discord_staff_access_event", lambda **_kwargs: None)
    monkeypatch.setattr(staff_manager, "get_application_user_identity", identity)
    monkeypatch.setattr(
        staff_manager, "list_application_user_server_identifiers", unexpected_servers
    )

    assert asyncio.run(staff_manager.build_staff_server_listing("123456789012345678")) == []


def test_staff_server_listing_fails_closed_when_live_inventory_is_unavailable(monkeypatch):
    async def identity(tenant_id):
        return {"id": tenant_id, "username": "customer"}

    async def unavailable(_tenant_id):
        raise RuntimeError("Panel unavailable")

    monkeypatch.setattr(
        staff_manager, "list_discord_staff_grants",
        lambda **_kwargs: [_grant(scope="all", resource_ids=[])],
    )
    monkeypatch.setattr(staff_manager, "get_database_path", lambda: "test.sqlite3")
    monkeypatch.setattr(staff_manager, "record_discord_staff_access_event", lambda **_kwargs: None)
    monkeypatch.setattr(staff_manager, "get_application_user_identity", identity)
    monkeypatch.setattr(staff_manager, "list_application_user_server_identifiers", unavailable)

    try:
        asyncio.run(staff_manager.build_staff_server_listing("123456789012345678"))
    except RuntimeError:
        pass
    else:
        raise AssertionError("Unavailable live inventory must not return an access list")


def test_staff_command_is_separate_and_hidden_from_public_help():
    import discord

    client = discord.Client(intents=discord.Intents.none())
    client.tree = discord.app_commands.CommandTree(client)
    staff_manager.register_staff_manager(client)

    command = client.tree.get_command("staff_servers")
    assert command is not None
    assert command.extras["public_help"] is False
    assert client.tree.get_command("server") is None


def test_staff_server_listing_audits_no_active_grant(monkeypatch):
    events = []
    monkeypatch.setattr(staff_manager, "list_discord_staff_grants", lambda **_kwargs: [])
    monkeypatch.setattr(staff_manager, "get_database_path", lambda: "test.sqlite3")
    monkeypatch.setattr(
        staff_manager, "record_discord_staff_access_event",
        lambda **kwargs: events.append(kwargs),
    )

    result = asyncio.run(
        staff_manager.build_staff_server_listing("123456789012345678", "987654321098765432")
    )

    assert result == []
    assert events == [{
        "discord_user_id": "123456789012345678",
        "guild_id": "987654321098765432",
        "command_name": "staff_servers",
        "capability": "server.discovery",
        "outcome": "denied",
        "reason_code": "no_active_grant",
        "database_path": "test.sqlite3",
    }]


def test_staff_server_discovery_requires_read_only_capability(monkeypatch):
    events = []

    async def identity(tenant_id):
        return {"id": tenant_id, "username": "customer"}

    async def servers(_tenant_id):
        return ["server-a"]

    monkeypatch.setattr(
        staff_manager, "list_discord_staff_grants",
        lambda **_kwargs: [_grant(capabilities=["integration.manage"])],
    )
    monkeypatch.setattr(staff_manager, "get_database_path", lambda: "test.sqlite3")
    monkeypatch.setattr(
        staff_manager, "record_discord_staff_access_event",
        lambda **kwargs: events.append(kwargs),
    )
    monkeypatch.setattr(staff_manager, "get_application_user_identity", identity)
    monkeypatch.setattr(staff_manager, "list_application_user_server_identifiers", servers)

    assert asyncio.run(staff_manager.build_staff_server_listing("123456789012345678")) == []
    assert len(events) == 1
    assert events[0]["outcome"] == "denied"
    assert events[0]["reason_code"] == "no_current_authorized_servers"
