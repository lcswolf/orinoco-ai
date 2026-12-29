"""Tests for privacy-safe Discord staff access audit events."""
import pytest

from orinoco.db import (
    CURRENT_SCHEMA_VERSION,
    initialise_database,
    list_discord_staff_access_events,
    record_discord_staff_access_event,
)


def test_staff_access_audit_records_actor_guild_capability_target_and_outcome(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)

    event_id = record_discord_staff_access_event(
        discord_user_id="123456789012345678",
        guild_id="987654321098765432",
        command_name="staff_servers",
        capability="server.discovery",
        tenant_id="42",
        server_identifier="server-abc",
        outcome="allowed",
        reason_code="live_grant_and_owner_match",
        database_path=database,
    )

    events = list_discord_staff_access_events(
        discord_user_id="123456789012345678",
        tenant_id="42",
        database_path=database,
    )
    assert len(events) == 1
    assert events[0]["event_id"] == event_id
    assert events[0]["guild_id"] == "987654321098765432"
    assert events[0]["command_name"] == "staff_servers"
    assert events[0]["capability"] == "server.discovery"
    assert events[0]["server_identifier"] == "server-abc"
    assert events[0]["outcome"] == "allowed"
    assert events[0]["reason_code"] == "live_grant_and_owner_match"
    assert CURRENT_SCHEMA_VERSION == 31


@pytest.mark.parametrize(
    "overrides",
    [
        {"discord_user_id": "not-a-discord-id"},
        {"guild_id": "not-a-guild-id"},
        {"command_name": "staff servers"},
        {"capability": "server discovery"},
        {"tenant_id": "customer-42"},
        {"server_identifier": "bad/server"},
        {"outcome": "maybe"},
        {"reason_code": "free text contains private data"},
    ],
)
def test_staff_access_audit_rejects_unbounded_or_untrusted_fields(tmp_path, overrides):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    args = {
        "discord_user_id": "123456789012345678",
        "guild_id": "987654321098765432",
        "command_name": "staff_servers",
        "capability": "server.discovery",
        "tenant_id": "42",
        "server_identifier": "server-abc",
        "outcome": "allowed",
        "reason_code": "live_grant_and_owner_match",
        "database_path": database,
    }
    args.update(overrides)
    with pytest.raises(ValueError):
        record_discord_staff_access_event(**args)


def test_staff_access_audit_is_bounded_and_newest_first(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    for index in range(3):
        record_discord_staff_access_event(
            discord_user_id="123456789012345678",
            guild_id=None,
            command_name="staff_servers",
            capability="server.discovery",
            outcome="denied",
            reason_code=f"no_active_grant_{index}",
            database_path=database,
        )
    events = list_discord_staff_access_events(limit=2, database_path=database)
    assert [event["reason_code"] for event in events] == [
        "no_active_grant_2", "no_active_grant_1"
    ]
