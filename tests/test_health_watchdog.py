from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orinoco.main import app
from orinoco.health_watchdog import (
    collect_observations,
    _default_base_url,
    read_health_state,
    write_state,
)


NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
client = TestClient(app)


def test_watchdog_collects_bounded_read_only_component_observations(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
    connection.close()

    responses = iter([
        (200, {"status": "ok", "service": "orinoco"}),
        (503, {"status": "ollama_unavailable", "service": "orinoco"}),
    ])
    monkeypatch.setattr("orinoco.health_watchdog._http_json", lambda url: next(responses))
    monkeypatch.setattr(
        "orinoco.health_watchdog.get_resource_profile",
        lambda: SimpleNamespace(
            cpu_count=3,
            memory_limit_bytes=6 * 1024 * 1024 * 1024,
            memory_current_bytes=2 * 1024 * 1024 * 1024,
            memory_available_bytes=4 * 1024 * 1024 * 1024,
        ),
    )

    observations = collect_observations(
        base_url="http://127.0.0.1:8000",
        database_path=database,
        now=NOW,
    )

    assert [item["name"] for item in observations] == [
        "web", "model_readiness", "database", "resources", "disk_space"
    ]
    assert [item["status"] for item in observations] == [
        "pass", "warning", "pass", "pass", "pass"
    ]
    assert all(item["observed_at"] == NOW.isoformat() for item in observations)



def test_watchdog_reports_resource_headroom_and_warns_when_memory_is_low(monkeypatch):
    from orinoco.health_watchdog import _resource_observation

    monkeypatch.setattr(
        "orinoco.health_watchdog.get_resource_profile",
        lambda: SimpleNamespace(
            cpu_count=4,
            memory_limit_bytes=2 * 1024 * 1024 * 1024,
            memory_current_bytes=1900 * 1024 * 1024,
            memory_available_bytes=148 * 1024 * 1024,
        ),
    )

    result = _resource_observation(NOW)

    assert result["name"] == "resources"
    assert result["status"] == "warning"
    assert result["cpu_count"] == 4
    assert result["memory_available_bytes"] == 148 * 1024 * 1024


def test_resource_health_aggregation_keeps_only_bounded_metrics():
    from orinoco.health import aggregate_health

    observation = {
        "name": "resources",
        "status": "pass",
        "observed_at": NOW.isoformat(),
        "cpu_count": 4,
        "memory_limit_bytes": 6 * 1024 * 1024 * 1024,
        "memory_current_bytes": 2 * 1024 * 1024 * 1024,
        "memory_available_bytes": 4 * 1024 * 1024 * 1024,
        "secret": "must-not-leak",
        "customer_content": "must-not-leak",
    }
    result = aggregate_health([observation], now=NOW)
    component = result["components"][0]

    assert component["cpu_count"] == 4
    assert component["memory_available_bytes"] == 4 * 1024 * 1024 * 1024
    assert "secret" not in component
    assert "customer_content" not in component


def test_backup_cycle_health_reports_recent_success_without_error_text(tmp_path, monkeypatch):
    from orinoco.health_watchdog import _backup_cycle_observation

    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    state = {
        "last_success_at": (NOW - timedelta(hours=12)).isoformat(),
        "last_attempt_at": (NOW - timedelta(hours=12)).isoformat(),
        "last_error": None,
        "private_detail": "must-not-leak",
    }
    (backup_root / ".scheduler-status.json").write_text(
        __import__("json").dumps(state), encoding="utf-8"
    )
    monkeypatch.setenv("ORINOCO_BACKUP_PATH", str(backup_root))
    monkeypatch.setattr("orinoco.runtime_settings.get_runtime_setting", lambda key: True)

    result = _backup_cycle_observation(NOW)

    assert result["name"] == "backup_cycle"
    assert result["status"] == "pass"
    assert result["last_success_age_seconds"] == 12 * 3600
    assert "private_detail" not in result
    assert "last_error" not in result


def test_backup_cycle_health_warns_on_failed_or_overdue_backup(tmp_path, monkeypatch):
    from orinoco.health_watchdog import _backup_cycle_observation

    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    state = {
        "last_success_at": (NOW - timedelta(hours=40)).isoformat(),
        "last_attempt_at": (NOW - timedelta(hours=1)).isoformat(),
        "last_error": "private exception detail",
    }
    (backup_root / ".scheduler-status.json").write_text(
        __import__("json").dumps(state), encoding="utf-8"
    )
    monkeypatch.setenv("ORINOCO_BACKUP_PATH", str(backup_root))
    monkeypatch.setattr("orinoco.runtime_settings.get_runtime_setting", lambda key: True)

    result = _backup_cycle_observation(NOW)

    assert result["status"] == "warning"
    assert result["last_success_age_seconds"] == 40 * 3600
    assert "private exception detail" not in str(result)


def test_backup_cycle_health_is_unknown_when_state_is_missing_or_feature_disabled(tmp_path, monkeypatch):
    from orinoco.health_watchdog import _backup_cycle_observation

    monkeypatch.setenv("ORINOCO_BACKUP_PATH", str(tmp_path / "missing"))
    monkeypatch.setattr("orinoco.runtime_settings.get_runtime_setting", lambda key: True)
    assert _backup_cycle_observation(NOW)["status"] == "unknown"

    monkeypatch.setattr("orinoco.runtime_settings.get_runtime_setting", lambda key: False)
    assert _backup_cycle_observation(NOW) is None


def test_backup_cycle_health_refuses_symlink_status_file(tmp_path, monkeypatch):
    from orinoco.health_watchdog import _backup_cycle_observation

    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    target = backup_root / "target.json"
    target.write_text("{}", encoding="utf-8")
    (backup_root / ".scheduler-status.json").symlink_to(target)
    monkeypatch.setenv("ORINOCO_BACKUP_PATH", str(backup_root))
    monkeypatch.setattr("orinoco.runtime_settings.get_runtime_setting", lambda key: True)

    assert _backup_cycle_observation(NOW)["status"] == "unknown"



def test_watchdog_rejects_non_loopback_probe_targets(tmp_path):
    with pytest.raises(ValueError):
        collect_observations(
            base_url="http://localhost.attacker.example:8000",
            database_path=tmp_path / "missing.sqlite3",
            now=NOW,
        )


def test_watchdog_requires_timezone_aware_clock(tmp_path):
    with pytest.raises(ValueError):
        collect_observations(
            database_path=tmp_path / "missing.sqlite3",
            now=datetime(2026, 12, 1, 12, 0),
        )


def test_watchdog_state_is_private_and_aggregated(tmp_path):
    state_path = tmp_path / "watchdog.json"
    observations = [
        {"name": "web", "status": "pass", "observed_at": NOW.isoformat()},
        {"name": "database", "status": "pass", "observed_at": NOW.isoformat()},
        {"name": "model_readiness", "status": "warning", "observed_at": NOW.isoformat()},
    ]

    write_state(observations, state_path)
    report = read_health_state(state_path, now=NOW)

    assert report["status"] == "degraded"
    assert [item["name"] for item in report["components"]] == [
        "web", "database", "model_readiness"
    ]
    assert state_path.stat().st_mode & 0o777 == 0o600


def test_watchdog_marks_stale_observations_unknown(tmp_path):
    state_path = tmp_path / "watchdog.json"
    old = NOW - timedelta(seconds=91)
    write_state(
        [{"name": "web", "status": "pass", "observed_at": old.isoformat()}],
        state_path,
    )

    report = read_health_state(state_path, now=NOW)

    assert report["status"] == "unknown"
    assert report["components"][0]["status"] == "unknown"


def test_watchdog_missing_or_malformed_state_is_unknown(tmp_path):
    missing = read_health_state(tmp_path / "missing.json", now=NOW)
    assert missing["status"] == "unknown"

    malformed = tmp_path / "malformed.json"
    malformed.write_text("not-json", encoding="utf-8")
    assert read_health_state(malformed, now=NOW)["status"] == "unknown"


def test_watchdog_refuses_symlink_state_files(tmp_path):
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "watchdog.json"
    link.symlink_to(target)

    with pytest.raises(OSError):
        write_state([], link)
    assert read_health_state(link, now=NOW)["status"] == "unknown"


def test_watchdog_state_output_is_bounded(tmp_path):
    state_path = tmp_path / "watchdog.json"
    huge = [{"name": "x" * 5000, "status": "pass", "observed_at": NOW.isoformat()}] * 20

    with pytest.raises(ValueError):
        write_state(huge, state_path)



def test_admin_health_endpoint_rejects_anonymous_access():
    response = client.get("/api/admin/health")

    assert response.status_code == 401



def test_watchdog_uses_pterodactyl_assigned_web_port(monkeypatch):
    monkeypatch.setenv("SERVER_PORT", "8123")
    assert _default_base_url() == "http://127.0.0.1:8123"


def test_watchdog_falls_back_for_invalid_web_port(monkeypatch):
    monkeypatch.setenv("SERVER_PORT", "not-a-port")
    assert _default_base_url() == "http://127.0.0.1:8000"


def test_watchdog_tracks_worker_restart_window_and_stable_recovery(tmp_path):
    import json
    from orinoco.health_watchdog import write_state

    state = tmp_path / "watchdog.json"
    start1 = NOW - timedelta(minutes=10)
    observation = {
        "name": "worker.discord",
        "status": "pass",
        "observed_at": NOW.isoformat(),
        "process_started_at": start1.isoformat(),
        "process_age_seconds": 600,
    }
    write_state([dict(observation)], state, now=NOW)
    first = json.loads(state.read_text(encoding="utf-8"))
    assert first["observations"][0]["restart_count_15m"] == 0

    start2 = NOW - timedelta(minutes=2)
    observation["process_started_at"] = start2.isoformat()
    write_state([dict(observation)], state, now=NOW)
    second = json.loads(state.read_text(encoding="utf-8"))
    assert second["observations"][0]["restart_count_15m"] == 1
    assert second["observations"][0]["stable_seconds"] == 120

    for minutes_ago in (1, 0):
        observation["process_started_at"] = (NOW - timedelta(minutes=minutes_ago)).isoformat()
        write_state([dict(observation)], state, now=NOW)
    latest = json.loads(state.read_text(encoding="utf-8"))
    assert latest["observations"][0]["restart_count_15m"] == 3
    assert latest["observations"][0]["status"] == "warning"


def test_watchdog_expires_old_worker_restart_timestamps(tmp_path):
    import json
    from orinoco.health_watchdog import write_state

    state = tmp_path / "watchdog.json"
    start1 = NOW - timedelta(hours=1)
    observation = {
        "name": "worker.discord",
        "status": "pass",
        "observed_at": (NOW - timedelta(minutes=20)).isoformat(),
        "process_started_at": start1.isoformat(),
        "process_age_seconds": 2400,
    }
    write_state([dict(observation)], state, now=NOW - timedelta(minutes=20))

    observation["observed_at"] = NOW.isoformat()
    observation["process_started_at"] = (NOW - timedelta(minutes=20)).isoformat()
    write_state([dict(observation)], state, now=NOW - timedelta(minutes=20))
    observation["process_age_seconds"] = 1200
    write_state([dict(observation)], state, now=NOW)

    latest = json.loads(state.read_text(encoding="utf-8"))
    assert latest["observations"][0]["restart_count_15m"] == 0


def test_cpu_sampler_calculates_percent_of_allocated_capacity(monkeypatch):
    from orinoco.health_watchdog import _CpuUsageSampler

    readings = iter([1_000_000, 5_000_000])
    monkeypatch.setattr("orinoco.health_watchdog.read_cpu_usage_usec", lambda: next(readings))
    sampler = _CpuUsageSampler()

    assert sampler.sample(cpu_capacity=2.0, monotonic_now=10.0) is None
    assert sampler.sample(cpu_capacity=2.0, monotonic_now=12.0) == 100.0


def test_cpu_sampler_rejects_counter_resets_and_invalid_intervals(monkeypatch):
    from orinoco.health_watchdog import _CpuUsageSampler

    readings = iter([5_000_000, 4_000_000, 8_000_000, 10_000_000])
    monkeypatch.setattr("orinoco.health_watchdog.read_cpu_usage_usec", lambda: next(readings))
    sampler = _CpuUsageSampler()

    assert sampler.sample(cpu_capacity=1.0, monotonic_now=10.0) is None
    assert sampler.sample(cpu_capacity=1.0, monotonic_now=20.0) is None
    assert sampler.sample(cpu_capacity=1, monotonic_now=20.5) is None
    assert sampler.sample(cpu_capacity=1, monotonic_now=21.5) == 100.0


def test_cpu_sampler_returns_unknown_when_counter_is_unavailable(monkeypatch):
    from orinoco.health_watchdog import _CpuUsageSampler

    readings = iter([None, 2_000_000, 3_000_000])
    monkeypatch.setattr("orinoco.health_watchdog.read_cpu_usage_usec", lambda: next(readings))
    sampler = _CpuUsageSampler()

    assert sampler.sample(cpu_capacity=2, monotonic_now=10.0) is None
    assert sampler.sample(cpu_capacity=2, monotonic_now=20.0) is None
    assert sampler.sample(cpu_capacity=2, monotonic_now=21.0) == 50.0



def test_cpu_sampler_uses_fractional_cpu_quota(monkeypatch):
    from orinoco.health_watchdog import _CpuUsageSampler

    readings = iter([0, 1_500_000])
    monkeypatch.setattr("orinoco.health_watchdog.read_cpu_usage_usec", lambda: next(readings))
    sampler = _CpuUsageSampler()

    assert sampler.sample(cpu_capacity=1.5, monotonic_now=10.0) is None
    assert sampler.sample(cpu_capacity=1.5, monotonic_now=11.0) == 100.0


def test_watchdog_persists_allowlisted_ten_minute_resource_history(tmp_path):
    from orinoco.health_watchdog import read_health_state

    state = tmp_path / "watchdog.json"
    first = {
        "name": "resources",
        "status": "pass",
        "observed_at": NOW.isoformat(),
        "cpu_usage_percent": 42.5,
        "cpu_capacity": 1.5,
        "memory_current_bytes": 1024,
        "memory_limit_bytes": 4096,
        "memory_available_bytes": 3072,
        "private_detail": "must-not-be-stored",
    }
    write_state([first], state)
    five_minutes = dict(first, observed_at=(NOW + timedelta(minutes=5)).isoformat(), cpu_usage_percent=80.0)
    write_state([five_minutes], state)
    ten_minutes = dict(first, observed_at=(NOW + timedelta(minutes=10)).isoformat(), cpu_usage_percent=65.0)
    write_state([ten_minutes], state)

    payload = json.loads(state.read_text(encoding="utf-8"))
    history = payload["resource_history"]
    assert len(history) == 2
    assert history[0]["cpu_usage_percent"] == 42.5
    assert history[1]["cpu_usage_percent"] == 65.0
    assert "private_detail" not in str(history)

    report = read_health_state(state, now=NOW + timedelta(minutes=10))
    assert len(report["resource_history"]) == 2


def test_resource_history_is_bounded_to_24_hours_and_144_points(tmp_path):
    from orinoco.health_watchdog import _append_resource_history

    history = []
    for index in range(160):
        timestamp = NOW + timedelta(minutes=10 * index)
        history.append({
            "observed_at": timestamp.isoformat(),
            "cpu_usage_percent": float(index % 100),
            "cpu_capacity": 1.0,
        })
    bounded = _append_resource_history(history, None)
    assert len(bounded) <= 144
    assert all(set(item) <= {"observed_at", "cpu_usage_percent", "cpu_capacity", "memory_current_bytes", "memory_limit_bytes", "memory_available_bytes"} for item in bounded)


def test_resource_history_discards_future_samples_when_clock_moves_backwards():
    from orinoco.health_watchdog import _append_resource_history

    future = {
        "observed_at": (NOW + timedelta(hours=1)).isoformat(),
        "cpu_usage_percent": 90.0,
    }
    current = {
        "observed_at": NOW.isoformat(),
        "cpu_usage_percent": 25.0,
    }
    result = _append_resource_history([future], current)
    assert result == [current]


def test_full_resource_history_stays_within_private_state_size_limit(tmp_path):
    state = tmp_path / "watchdog.json"
    for index in range(144):
        timestamp = NOW - timedelta(minutes=10 * (143 - index))
        observation = {
            "name": "resources",
            "status": "pass",
            "observed_at": timestamp.isoformat(),
            "cpu_usage_percent": float(index % 100),
            "cpu_capacity": 1.5,
            "memory_current_bytes": 2 * 1024 * 1024 * 1024,
            "memory_limit_bytes": 6 * 1024 * 1024 * 1024,
            "memory_available_bytes": 4 * 1024 * 1024 * 1024,
        }
        write_state([observation], state)
    assert state.stat().st_size <= 32 * 1024
    assert state.stat().st_mode & 0o777 == 0o600


def test_resource_history_is_empty_when_all_samples_are_older_than_24_hours(tmp_path):
    from orinoco.health_watchdog import read_health_state

    state = tmp_path / "watchdog.json"
    old = NOW - timedelta(hours=25)
    write_state([{
        "name": "resources",
        "status": "pass",
        "observed_at": old.isoformat(),
        "cpu_usage_percent": 50.0,
    }], state)
    report = read_health_state(state, now=NOW)
    assert report["resource_history"] == []
