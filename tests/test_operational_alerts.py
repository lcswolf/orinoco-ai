from __future__ import annotations

import json

import pytest

from orinoco import db


def test_operational_alert_open_repeat_recovery_and_reopen(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)

    opened = db.record_operational_alert(
        "discord.discord.queue_stuck", "discord.queue_stuck", "discord", "warning",
        True, database_path=path,
    )
    assert opened["status"] == "active"
    assert opened["event"] == "opened"
    assert opened["emitted"] is True

    repeated = db.record_operational_alert(
        "discord.discord.queue_stuck", "discord.queue_stuck", "discord", "warning",
        True, cooldown_seconds=86400, database_path=path,
    )
    assert repeated["status"] == "active"
    assert repeated["event"] is None
    assert repeated["emitted"] is False
    assert repeated["occurrence_count"] == 2

    recovered = db.record_operational_alert(
        "discord.discord.queue_stuck", "discord.queue_stuck", "discord", "warning",
        False, database_path=path,
    )
    assert recovered["status"] == "recovered"
    assert recovered["event"] == "recovered"

    reopened = db.record_operational_alert(
        "discord.discord.queue_stuck", "discord.queue_stuck", "discord", "warning",
        True, database_path=path,
    )
    assert reopened["status"] == "active"
    assert reopened["event"] == "opened"
    assert reopened["occurrence_count"] == 1

    history = db.list_operational_alerts(database_path=path)
    assert len(history) == 1
    assert history[0]["status"] == "active"
    assert history[0]["alert_code"] == "discord.queue_stuck"

    import sqlite3
    with sqlite3.connect(path) as connection:
        events = connection.execute(
            "SELECT event_type FROM operational_alert_events ORDER BY id"
        ).fetchall()
    assert [row[0] for row in events] == ["opened", "recovered", "opened"]


def test_operational_alert_recovery_without_active_alert_is_noop(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    result = db.record_operational_alert(
        "llm.llm.model.unavailable", "llm.llm.model.unavailable", "llm", "critical",
        False, database_path=path,
    )
    assert result["event"] is None
    assert result["emitted"] is False
    assert db.list_operational_alerts(database_path=path) == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"alert_key": "customer123.server456", "alert_code": "safe.code", "component": "discord"},
        {"alert_key": "discord.safe.code", "alert_code": "Bad Code", "component": "discord"},
        {"alert_key": "safe.key", "alert_code": "safe.code", "component": "Discord"},
    ],
)
def test_operational_alert_rejects_unbounded_identifiers(tmp_path, kwargs):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    with pytest.raises(ValueError):
        db.record_operational_alert(
            kwargs["alert_key"], kwargs["alert_code"], kwargs["component"], "warning",
            True, database_path=path,
        )


def test_operational_alert_history_is_bounded_and_filters_active(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    for index in range(3):
        db.record_operational_alert(
            ["service.service.unavailable", "service.service.degraded", "service.service.timeout"][index], "service.unavailable", "service", "warning",
            True, database_path=path,
        )
    db.record_operational_alert(
        "service.service.unavailable", "service.unavailable", "service", "warning",
        False, database_path=path,
    )
    assert len(db.list_operational_alerts(limit=2, database_path=path)) == 2
    active = db.list_operational_alerts(active_only=True, database_path=path)
    assert {item["alert_key"] for item in active} == {"service.service.degraded", "service.service.timeout"}


def test_operational_alert_store_caps_total_current_records_and_prunes_recovered(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    for index in range(500):
        code = f"alert_{index}"
        db.record_operational_alert(f"service.{code}", code, "service", "warning", True, database_path=path)
    db.record_operational_alert("service.alert_0", "alert_0", "service", "warning", False, database_path=path)
    db.record_operational_alert("service.new_alert", "new_alert", "service", "warning", True, database_path=path)
    history = db.list_operational_alerts(limit=500, database_path=path)
    assert len(history) == 500
    assert all(item["alert_key"] != "service.alert_0" for item in history)


def test_operational_alert_store_never_evicts_active_records(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    db.initialise_database(path)
    for index in range(500):
        code = f"active_{index}"
        db.record_operational_alert(f"service.{code}", code, "service", "warning", True, database_path=path)
    with pytest.raises(RuntimeError, match="capacity reached"):
        db.record_operational_alert("service.extra_alert", "extra_alert", "service", "warning", True, database_path=path)
    assert len(db.list_operational_alerts(limit=500, database_path=path)) == 500
