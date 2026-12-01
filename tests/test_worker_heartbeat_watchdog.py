from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from orinoco.heartbeats import write_heartbeat
from orinoco.health_watchdog import collect_observations


NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def test_watchdog_includes_enabled_backup_heartbeat(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
    connection.close()

    monkeypatch.setenv("ORINOCO_HEARTBEAT_DIR", str(tmp_path / "heartbeats"))
    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "true")
    monkeypatch.setenv("ENABLE_DISCORD", "false")
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    responses = iter([
        (200, {"status": "ok", "service": "orinoco"}),
        (200, {"status": "ready"}),
    ])
    monkeypatch.setattr("orinoco.health_watchdog._http_json", lambda url: next(responses))

    old = NOW - timedelta(seconds=30)
    write_heartbeat("backup_scheduler", now=old, directory=tmp_path / "heartbeats")
    observations = collect_observations(
        base_url="http://127.0.0.1:8000",
        database_path=database,
        now=NOW,
    )

    worker = next(item for item in observations if item["name"] == "worker.backup_scheduler")
    assert worker["status"] == "pass"
    assert worker["observed_at"] == old.isoformat()


def test_watchdog_marks_missing_enabled_worker_unknown(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
    connection.close()

    monkeypatch.setenv("ORINOCO_HEARTBEAT_DIR", str(tmp_path / "heartbeats"))
    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "true")
    monkeypatch.setenv("ENABLE_DISCORD", "false")
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    responses = iter([
        (200, {"status": "ok", "service": "orinoco"}),
        (200, {"status": "ready"}),
    ])
    monkeypatch.setattr("orinoco.health_watchdog._http_json", lambda url: next(responses))

    observations = collect_observations(
        base_url="http://127.0.0.1:8000",
        database_path=database,
        now=NOW,
    )

    worker = next(item for item in observations if item["name"] == "worker.backup_scheduler")
    assert worker["status"] == "unknown"
