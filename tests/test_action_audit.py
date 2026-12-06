"""Tests for the persistent, redacted customer-action audit journal."""

import json

import pytest

from orinoco.actions.audit import ActionAuditError, list_action_events, record_action_event
from orinoco.db import CURRENT_SCHEMA_VERSION, initialise_database


def test_action_audit_persists_lifecycle_events_and_jsonl_mirror(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    log = tmp_path / "logs" / "actions.jsonl"
    monkeypatch.setenv("ORINOCO_ACTION_LOG_PATH", str(log))
    initialise_database(database)

    requested = record_action_event(
        operation="pterodactyl.server.restart",
        source="discord_dm",
        status="awaiting_confirmation",
        actor_user_id=42,
        discord_user_id="123456789",
        server_identifier="server-uuid-1",
        confirmation_state="pending",
        result_summary="Waiting for the customer to confirm the restart.",
        database_path=database,
    )
    completed = record_action_event(
        operation="pterodactyl.server.restart",
        source="discord_dm",
        status="succeeded",
        actor_user_id=42,
        discord_user_id="123456789",
        server_identifier="server-uuid-1",
        action_ref=requested["action_ref"],
        approval_id="a" * 32,
        confirmation_state="confirmed",
        result_summary="Restart accepted and verified by a fresh status check.",
        verification_status="verified",
        database_path=database,
    )

    events = list_action_events(actor_user_id=42, database_path=database)
    assert [event["status"] for event in events] == ["succeeded", "awaiting_confirmation"]
    assert events[0]["action_ref"] == events[1]["action_ref"] == requested["action_ref"]
    assert completed["verification_status"] == "verified"
    assert events[0]["approval_id"] == "a" * 32
    mirrored = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(mirrored) == 2
    assert mirrored[-1]["action_ref"] == requested["action_ref"]
    assert mirrored[-1]["approval_id"] == "a" * 32
    assert CURRENT_SCHEMA_VERSION == 23


def test_action_audit_rejects_untrusted_or_sensitive_fields(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    with pytest.raises(ActionAuditError):
        record_action_event(
            operation="restart; DROP TABLE users",
            source="discord_dm",
            status="requested",
            database_path=database,
        )
    with pytest.raises(ActionAuditError):
        record_action_event(
            operation="server.restart",
            source="discord_dm",
            status="requested",
            result_summary="api_key=super-secret",
            database_path=database,
        )


def test_action_audit_filters_are_bounded_and_allowlisted(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    record_action_event(
        operation="server.status",
        source="system",
        status="unavailable",
        database_path=database,
    )
    assert len(list_action_events(status="unavailable", database_path=database)) == 1
    assert len(list_action_events(operation="server.status", database_path=database)) == 1
    assert len(list_action_events(server_identifier="test-server", database_path=database)) == 0
    from datetime import UTC, datetime
    record_action_event(
        operation="server.restart",
        source="discord_dm",
        status="succeeded",
        server_identifier="test-server",
        database_path=database,
    )
    today = datetime.now(UTC).date().isoformat()
    assert len(list_action_events(source="discord_dm", database_path=database)) == 1
    assert len(list_action_events(
        source="discord_dm", created_from=today, created_to=today,
        database_path=database,
    )) == 1
    with pytest.raises(ActionAuditError):
        list_action_events(status="anything", database_path=database)
    with pytest.raises(ActionAuditError):
        list_action_events(limit=501, database_path=database)
    with pytest.raises(ActionAuditError):
        list_action_events(source="unknown", database_path=database)
    with pytest.raises(ActionAuditError):
        list_action_events(created_from="not-a-date", database_path=database)
    with pytest.raises(ActionAuditError):
        list_action_events(created_from="2026-12-07", created_to="2026-12-06", database_path=database)


def test_action_log_reader_returns_the_jsonl_mirror(tmp_path, monkeypatch):
    from orinoco.actions.audit import read_action_log

    database = tmp_path / "orinoco.sqlite3"
    log = tmp_path / "logs" / "actions.jsonl"
    monkeypatch.setenv("ORINOCO_ACTION_LOG_PATH", str(log))
    initialise_database(database)
    event = record_action_event(
        operation="server.status",
        source="discord_dm",
        status="unavailable",
        result_summary="Status lookup is not configured.",
        database_path=database,
    )
    lines = read_action_log().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["action_ref"] == event["action_ref"]
