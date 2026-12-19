from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from orinoco.heartbeats import (
    expected_worker_components,
    read_expected_heartbeats,
    read_heartbeat,
    write_heartbeat,
)


NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def test_heartbeat_write_is_private_and_contains_only_allowlisted_fields(tmp_path):
    path = tmp_path / "discord.json"
    write_heartbeat("discord", now=NOW, directory=tmp_path)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert set(payload) == {"component", "status", "observed_at", "process_started_at"}
    assert payload["component"] == "discord"
    assert payload["status"] == "pass"
    assert path.stat().st_mode & 0o777 == 0o600
    assert read_heartbeat("discord", now=NOW, directory=tmp_path)["status"] == "pass"


def test_discord_queue_heartbeat_round_trips_only_allowlisted_metrics(tmp_path):
    write_heartbeat(
        "discord_queue", "warning", now=NOW, directory=tmp_path,
        details={"queue_depth": 3, "oldest_wait_seconds": 121.5, "processing_seconds": 12.0},
    )
    result = read_heartbeat("discord_queue", now=NOW, directory=tmp_path)
    assert result["queue_depth"] == 3
    assert result["oldest_wait_seconds"] == 121.5
    assert result["processing_seconds"] == 12.0

    with pytest.raises(ValueError):
        write_heartbeat("discord_queue", details={"message": "private content"}, directory=tmp_path)
    with pytest.raises(ValueError):
        write_heartbeat("discord", details={"queue_depth": 1}, directory=tmp_path)


def test_discord_queue_status_warns_on_old_wait_or_long_active_work():
    from orinoco.heartbeats import discord_queue_status

    assert discord_queue_status(True, 0, 8, 119, 0) == "pass"
    assert discord_queue_status(True, 0, 8, 120, 0) == "warning"
    assert discord_queue_status(True, 0, 8, 0, 300) == "warning"
    assert discord_queue_status(False, 0, 8, 0, 0) == "fail"


def test_heartbeat_missing_malformed_or_future_is_unknown(tmp_path):
    assert read_heartbeat("backup_scheduler", now=NOW, directory=tmp_path)["status"] == "unknown"

    malformed = tmp_path / "backup_scheduler.json"
    malformed.write_text("invalid", encoding="utf-8")
    assert read_heartbeat("backup_scheduler", now=NOW, directory=tmp_path)["status"] == "unknown"
    malformed.write_text(json.dumps({"component": "backup_scheduler", "status": [], "observed_at": NOW.isoformat()}), encoding="utf-8")
    assert read_heartbeat("backup_scheduler", now=NOW, directory=tmp_path)["status"] == "unknown"

    write_heartbeat(
        "backup_scheduler",
        now=NOW + timedelta(seconds=1),
        directory=tmp_path,
    )
    assert read_heartbeat("backup_scheduler", now=NOW, directory=tmp_path)["status"] == "unknown"


def test_heartbeat_rejects_bad_component_status_and_naive_time(tmp_path):
    with pytest.raises(ValueError):
        write_heartbeat("../discord", directory=tmp_path)
    with pytest.raises(ValueError):
        write_heartbeat("discord", "unknown", directory=tmp_path)
    with pytest.raises(ValueError):
        write_heartbeat("discord", [], directory=tmp_path)
    with pytest.raises(ValueError):
        write_heartbeat("discord", now=datetime(2026, 12, 1), directory=tmp_path)


def test_heartbeat_refuses_symlink_target(tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    link = tmp_path / "discord.json"
    link.symlink_to(outside)

    with pytest.raises(OSError):
        write_heartbeat("discord", directory=tmp_path)
    assert read_heartbeat("discord", now=NOW, directory=tmp_path)["status"] == "unknown"


def test_only_enabled_optional_workers_are_expected():
    assert expected_worker_components({}) == ()
    assert expected_worker_components({
        "ORINOCO_BACKUP_ENABLED": "true",
        "ENABLE_DISCORD": "false",
        "DISCORD_TOKEN": "unused",
    }) == ("backup_scheduler",)
    assert expected_worker_components({
        "ORINOCO_BACKUP_ENABLED": "false",
        "ENABLE_DISCORD": "true",
        "DISCORD_TOKEN": "secret",
    }) == ("discord", "discord_queue")
    assert expected_worker_components({
        "ENABLE_DISCORD": "true",
        "DISCORD_TOKEN": "",
    }) == ()


def test_expected_heartbeat_missing_is_unknown_and_fresh_is_reported(tmp_path):
    env = {"ORINOCO_BACKUP_ENABLED": "true"}
    missing = read_expected_heartbeats(now=NOW, directory=tmp_path, environ=env)
    assert missing[0]["name"] == "worker.backup_scheduler"
    assert missing[0]["status"] == "unknown"

    write_heartbeat("backup_scheduler", now=NOW, directory=tmp_path)
    fresh = read_expected_heartbeats(now=NOW, directory=tmp_path, environ=env)
    assert fresh[0]["status"] == "pass"


def test_database_stored_discord_token_marks_worker_heartbeat_expected(monkeypatch):
    from orinoco import runtime_settings
    from orinoco.discord import credentials

    monkeypatch.setattr(
        runtime_settings,
        "get_runtime_setting",
        lambda key: key == "modules.discord",
    )
    monkeypatch.setattr(credentials, "discord_bot_token_configured", lambda: True)

    assert expected_worker_components() == ("discord", "discord_queue")



def test_unavailable_discord_credential_store_does_not_crash_watchdog(monkeypatch):
    from orinoco import runtime_settings
    from orinoco.discord import credentials

    monkeypatch.setattr(
        runtime_settings,
        "get_runtime_setting",
        lambda key: key == "modules.discord",
    )

    def unavailable():
        raise PermissionError("database directory is unavailable")

    monkeypatch.setattr(credentials, "discord_bot_token_configured", unavailable)
    assert expected_worker_components() == ()




def test_hosting_monitoring_worker_is_expected_only_when_both_modules_enabled():
    assert expected_worker_components({
        "ENABLE_HOSTING_SUPPORT": "true",
        "ENABLE_HOSTING_MONITORING": "true",
    }) == ("hosting_monitoring",)
    assert expected_worker_components({
        "ENABLE_HOSTING_SUPPORT": "false",
        "ENABLE_HOSTING_MONITORING": "true",
    }) == ()


def test_database_settings_expect_hosting_monitoring_heartbeat(monkeypatch):
    from orinoco import runtime_settings
    from orinoco.discord import credentials

    monkeypatch.setattr(
        runtime_settings,
        "get_runtime_setting",
        lambda key: key in {"modules.hosting_support", "modules.hosting_monitoring"},
    )
    monkeypatch.setattr(credentials, "discord_bot_token_configured", lambda: False)

    assert expected_worker_components() == ("hosting_monitoring",)


def test_worker_heartbeat_reports_stable_process_identity_and_age(tmp_path, monkeypatch):
    import orinoco.heartbeats as heartbeats

    monkeypatch.setattr(heartbeats, "_PROCESS_STARTED_AT", NOW - timedelta(seconds=45))
    write_heartbeat("discord", now=NOW, directory=tmp_path)
    result = read_heartbeat("discord", now=NOW, directory=tmp_path)

    assert result["process_started_at"] == (NOW - timedelta(seconds=45)).isoformat()
    assert result["process_age_seconds"] == 45


def test_worker_heartbeat_rejects_future_or_after_observation_process_start(tmp_path):
    path = tmp_path / "discord.json"
    path.write_text(json.dumps({
        "component": "discord",
        "status": "pass",
        "observed_at": NOW.isoformat(),
        "process_started_at": (NOW + timedelta(seconds=1)).isoformat(),
    }), encoding="utf-8")
    result = read_heartbeat("discord", now=NOW, directory=tmp_path)
    assert "process_started_at" not in result
    assert "process_age_seconds" not in result



def test_discord_status_post_heartbeat_is_expected_only_when_enabled():
    base = {
        "ENABLE_DISCORD": "true",
        "DISCORD_TOKEN": "token",
        "ENABLE_HOSTING_SUPPORT": "true",
        "ORINOCO_DISCORD_STATUS_POSTS_ENABLED": "false",
    }
    assert "discord_status_posts" not in expected_worker_components(base)

    enabled = dict(base, ORINOCO_DISCORD_STATUS_POSTS_ENABLED="true")
    assert "discord_status_posts" in expected_worker_components(enabled)

    disabled_hosting = dict(enabled, ENABLE_HOSTING_SUPPORT="false")
    assert "discord_status_posts" not in expected_worker_components(disabled_hosting)
