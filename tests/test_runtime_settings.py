"""Tests for the process-startup administrator settings snapshot."""

from orinoco.db import create_user, initialise_database, update_application_settings
from orinoco.runtime_settings import load_runtime_settings, reset_runtime_settings


def test_saved_settings_override_environment_after_runtime_reload(tmp_path, monkeypatch):
    database = tmp_path / "runtime-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("AI_MODEL", "qwen3:4b")
    initialise_database(database)
    admin = create_user(
        "runtimeadmin",
        "a-long-runtime-admin-password-123",
        role="admin",
        database_path=database,
    )
    update_application_settings(
        {"ai.model": "qwen2.5:1.5b", "ai.context": 4096, "ai.cpu_mode": "performance", "system.timezone": "Europe/Paris", "backups.enabled": True, "backups.time": "04:30", "backups.retention_days": 30, "ai.auto_download_model": False},
        updated_by_user_id=admin.id,
        database_path=database,
    )
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["ai.model"] == "qwen2.5:1.5b"
        assert active["ai.context"] == 4096
        assert active["ai.cpu_mode"] == "performance"
        assert active["modules.discord"] is False
        assert active["system.timezone"] == "Europe/Paris"
        assert active["backups.enabled"] is True
        assert active["backups.time"] == "04:30"
        assert active["backups.retention_days"] == 30
        assert active["ai.auto_download_model"] is False
    finally:
        reset_runtime_settings()


def test_runtime_settings_keep_legacy_environment_as_fallback(tmp_path, monkeypatch):
    database = tmp_path / "runtime-settings-fallback.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("AI_MODEL", "qwen3:4b")
    monkeypatch.setenv("MODEL_CONTEXT", "3072")
    initialise_database(database)
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["ai.model"] == "qwen3:4b"
        assert active["ai.context"] == 3072
        assert active["ai.auto_download_model"] is True
    finally:
        reset_runtime_settings()


def test_startup_settings_cli_emits_tab_delimited_bootstrap_values(tmp_path, monkeypatch, capsys):
    from orinoco.runtime_settings import main

    database = tmp_path / "bootstrap.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("AI_MODEL", "qwen2.5:1.5b")
    monkeypatch.setenv("MODEL_CONTEXT", "4096")
    monkeypatch.setenv("AI_THREADS", "2")
    monkeypatch.setenv("ORINOCO_CPU_MODE", "performance")
    monkeypatch.setenv("OLLAMA_KEEP_ALIVE", "30m")
    monkeypatch.setenv("AUTO_DOWNLOAD_MODEL", "false")
    monkeypatch.setenv("TIMEZONE", "Europe/Paris")

    assert main() == 0
    output = capsys.readouterr().out.strip()
    reset_runtime_settings()
    assert output == "qwen2.5:1.5b\t4096\t2\tperformance\t30m\tfalse\tEurope/Paris"
