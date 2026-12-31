from __future__ import annotations

from pathlib import Path

from orinoco.db import initialise_database, list_operational_alerts
from orinoco.health_alerts import sync_health_alerts


def _observation(name: str, status: str) -> dict[str, object]:
    return {
        "name": name,
        "status": status,
        "observed_at": "2026-12-18T12:00:00+00:00",
        "summary": "must not be stored",
        "customer_id": "private-customer",
    }


def test_health_warning_opens_one_deduplicated_admin_alert(tmp_path: Path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    observation = _observation("model_readiness", "warning")

    sync_health_alerts([observation, dict(observation)], database_path=database)
    first = list_operational_alerts(active_only=True, database_path=database)
    assert len(first) == 1
    assert first[0]["alert_key"] == "llm.degraded"
    assert first[0]["severity"] == "warning"

    sync_health_alerts([observation], database_path=database)
    repeated = list_operational_alerts(active_only=True, database_path=database)
    assert len(repeated) == 1
    assert repeated[0]["occurrence_count"] == 1


def test_health_failure_escalates_warning_and_recovery_closes_both(tmp_path: Path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)

    sync_health_alerts([_observation("web", "warning")], database_path=database)
    sync_health_alerts([_observation("web", "fail")], database_path=database)
    active = list_operational_alerts(active_only=True, database_path=database)
    assert [item["alert_key"] for item in active] == ["web.unavailable"]

    sync_health_alerts([_observation("web", "pass")], database_path=database)
    history = list_operational_alerts(database_path=database)
    assert {item["alert_key"]: item["status"] for item in history} == {
        "web.unavailable": "recovered",
        "web.degraded": "recovered",
    }


def test_unknown_and_unmapped_observations_do_not_change_alerts(tmp_path: Path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)

    sync_health_alerts([_observation("worker.discord", "fail")], database_path=database)
    sync_health_alerts([
        _observation("worker.discord", "unknown"),
        _observation("untrusted.component", "fail"),
    ], database_path=database)

    active = list_operational_alerts(active_only=True, database_path=database)
    assert [item["alert_key"] for item in active] == ["discord.unavailable"]


def test_health_alert_mapping_uses_only_fixed_catalogue_components(tmp_path: Path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)

    sync_health_alerts([
        _observation("disk_space", "fail"),
        _observation("worker.backup_scheduler", "warning"),
        _observation("worker.discord_queue", "fail"),
    ], database_path=database)

    keys = {item["alert_key"] for item in list_operational_alerts(active_only=True, database_path=database)}
    assert keys == {"storage.unavailable", "scheduler.degraded", "discord.unavailable"}
    assert "private-customer" not in str(list_operational_alerts(database_path=database))
    assert "must not be stored" not in str(list_operational_alerts(database_path=database))


def test_malformed_status_values_are_ignored_without_writing_alerts(tmp_path: Path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    malformed = _observation("web", "fail")
    malformed["status"] = ["fail"]
    sync_health_alerts([malformed], database_path=database)
    assert list_operational_alerts(database_path=database) == []


def test_resource_and_backup_observations_open_independent_alerts(tmp_path: Path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)

    sync_health_alerts([
        _observation("resources", "warning"),
        _observation("backup_cycle", "warning"),
    ], database_path=database)

    active = list_operational_alerts(active_only=True, database_path=database)
    assert {item["alert_key"] for item in active} == {
        "performance.degraded",
        "backup.degraded",
    }


def test_resource_and_backup_recovery_do_not_clear_each_others_alerts(tmp_path: Path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)

    sync_health_alerts([
        _observation("resources", "warning"),
        _observation("backup_cycle", "warning"),
    ], database_path=database)
    sync_health_alerts([
        _observation("resources", "pass"),
    ], database_path=database)

    active = list_operational_alerts(active_only=True, database_path=database)
    assert [item["alert_key"] for item in active] == ["backup.degraded"]
