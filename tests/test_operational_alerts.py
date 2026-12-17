from __future__ import annotations

import sqlite3

import pytest

from orinoco import db


def _record(path, component, code, active=True):
    return db.record_operational_alert(
        f"{component}.{code}", code, component, "warning", active, database_path=path,
    )


def test_operational_alert_open_repeat_recovery_and_reopen(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    opened = _record(path, "discord", "queue_stuck")
    assert opened["status"] == "active"
    assert opened["event"] == "opened"
    assert opened["emitted"] is True
    repeated = db.record_operational_alert(
        "discord.queue_stuck", "queue_stuck", "discord", "warning",
        True, cooldown_seconds=86400, database_path=path,
    )
    assert repeated["status"] == "active"
    assert repeated["event"] is None
    assert repeated["emitted"] is False
    assert repeated["occurrence_count"] == 2
    recovered = _record(path, "discord", "queue_stuck", False)
    assert recovered["status"] == "recovered"
    assert recovered["event"] == "recovered"
    reopened = _record(path, "discord", "queue_stuck")
    assert reopened["status"] == "active"
    assert reopened["event"] == "opened"
    assert reopened["occurrence_count"] == 1
    history = db.list_operational_alerts(database_path=path)
    assert len(history) == 1
    assert history[0]["status"] == "active"
    assert history[0]["alert_code"] == "queue_stuck"
    with sqlite3.connect(path) as connection:
        events = connection.execute(
            "SELECT event_type FROM operational_alert_events ORDER BY id"
        ).fetchall()
    assert [row[0] for row in events] == ["opened", "recovered", "opened"]


def test_operational_alert_recovery_without_active_alert_is_noop(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    result = _record(path, "llm", "model_unavailable", False)
    assert result["event"] is None
    assert result["emitted"] is False
    assert db.list_operational_alerts(database_path=path) == []


@pytest.mark.parametrize(
    "alert_key,alert_code,component",
    [
        ("customer123.server456", "queue_stuck", "discord"),
        ("discord.queue_stuck", "customer123", "discord"),
        ("customer123.queue_stuck", "queue_stuck", "customer123"),
        ("discord.queue_stuck.extra", "queue_stuck", "discord"),
    ],
)
def test_operational_alert_rejects_customer_or_non_catalogue_identifiers(
    tmp_path, alert_key, alert_code, component,
):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    with pytest.raises(ValueError):
        db.record_operational_alert(
            alert_key, alert_code, component, "warning", True, database_path=path,
        )


def test_operational_alert_history_is_bounded_and_filters_active(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    for code in ("unavailable", "degraded", "timeout"):
        _record(path, "service", code)
    _record(path, "service", "unavailable", False)
    assert len(db.list_operational_alerts(limit=2, database_path=path)) == 2
    active = db.list_operational_alerts(active_only=True, database_path=path)
    assert {item["alert_key"] for item in active} == {"service.degraded", "service.timeout"}


def test_operational_alert_store_caps_total_current_records_and_prunes_recovered(tmp_path, monkeypatch):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    monkeypatch.setattr(db, "_MAX_OPERATIONAL_ALERTS", 2)
    _record(path, "service", "unavailable")
    _record(path, "service", "degraded")
    _record(path, "service", "unavailable", False)
    _record(path, "service", "timeout")
    history = db.list_operational_alerts(limit=500, database_path=path)
    assert len(history) == 2
    assert all(item["alert_key"] != "service.unavailable" for item in history)


def test_operational_alert_store_never_evicts_active_records(tmp_path, monkeypatch):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    monkeypatch.setattr(db, "_MAX_OPERATIONAL_ALERTS", 2)
    _record(path, "service", "unavailable")
    _record(path, "service", "degraded")
    with pytest.raises(RuntimeError, match="capacity reached"):
        _record(path, "service", "timeout")
    assert len(db.list_operational_alerts(limit=500, database_path=path)) == 2


def test_operational_alert_rejects_non_string_severity(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    with pytest.raises(ValueError, match="severity"):
        db.record_operational_alert(
            "discord.queue_stuck", "queue_stuck", "discord", [], True, database_path=path,
        )


def test_operational_alert_acknowledgement_is_attributed_and_cleared_on_reopen(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    admin = db.create_user("adminuser", "correct horse battery staple", role="admin", database_path=path)
    _record(path, "discord", "queue_stuck")
    acknowledged = db.acknowledge_operational_alert("discord.queue_stuck", admin.id, database_path=path)
    assert acknowledged["acknowledged_by_user_id"] == admin.id
    history = db.list_operational_alerts(database_path=path)
    assert history[0]["acknowledged_at"] == acknowledged["acknowledged_at"]
    again = db.acknowledge_operational_alert("discord.queue_stuck", admin.id, database_path=path)
    assert again == acknowledged
    _record(path, "discord", "queue_stuck", False)
    _record(path, "discord", "queue_stuck", True)
    reopened = db.list_operational_alerts(database_path=path)
    assert reopened[0]["acknowledged_by_user_id"] is None
    assert reopened[0]["acknowledged_at"] is None


def test_operational_alert_acknowledgement_rejects_unknown_and_recovered_alerts(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    admin = db.create_user("adminuser", "correct horse battery staple", role="admin", database_path=path)
    with pytest.raises(LookupError):
        db.acknowledge_operational_alert("discord.queue_stuck", admin.id, database_path=path)
    _record(path, "discord", "queue_stuck")
    _record(path, "discord", "queue_stuck", False)
    with pytest.raises(ValueError, match="active"):
        db.acknowledge_operational_alert("discord.queue_stuck", admin.id, database_path=path)
