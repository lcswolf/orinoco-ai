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


def test_saved_capacity_and_document_quotas_override_legacy_environment(tmp_path, monkeypatch):
    database = tmp_path / "runtime-quota-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_MAX_MEMORIES_PER_USER", "25")
    monkeypatch.setenv("ORINOCO_MAX_REQUEST_BODY_BYTES", "2097152")
    monkeypatch.setenv("ORINOCO_USER_DOCUMENT_QUOTA_BYTES", "10485760")
    monkeypatch.setenv("ORINOCO_USER_DOCUMENT_QUOTA_FILES", "12")
    initialise_database(database)
    admin = create_user(
        "quotaruntimeadmin",
        "a-long-runtime-admin-password-123",
        role="admin",
        database_path=database,
    )
    update_application_settings(
        {
            "limits.memories_per_user": 250,
            "limits.request_body_bytes": 4194304,
            "documents.user_quota_bytes": 20971520,
            "documents.user_quota_files": 30,
            "documents.shared_quota_bytes": 524288000,
            "documents.shared_quota_files": 75,
        },
        updated_by_user_id=admin.id,
        database_path=database,
    )
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["limits.memories_per_user"] == 250
        assert active["limits.request_body_bytes"] == 4194304
        assert active["documents.user_quota_bytes"] == 20971520
        assert active["documents.user_quota_files"] == 30
        assert active["documents.shared_quota_bytes"] == 524288000
        assert active["documents.shared_quota_files"] == 75
        from orinoco.db import _max_memories_per_user
        from orinoco.documents.routes import _document_quota

        assert _max_memories_per_user() == 250
        assert _document_quota("private") == (20971520, 30)
        assert _document_quota("shared") == (524288000, 75)
    finally:
        reset_runtime_settings()


def test_discord_and_queue_settings_override_legacy_environment(tmp_path, monkeypatch):
    database = tmp_path / "runtime-discord-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_MAX_PENDING_GENERATIONS", "4")
    monkeypatch.setenv("ORINOCO_DISCORD_QUEUE_SIZE", "6")
    initialise_database(database)
    admin = create_user(
        "discordruntimeadmin",
        "a-long-runtime-admin-password-123",
        role="admin",
        database_path=database,
    )
    update_application_settings(
        {
            "limits.max_pending_generations": 12,
            "discord.queue_size": 16,
            "discord.ack_delay_seconds": "3.5",
            "discord.ack_processing_message": "Still working on it…",
            "discord.ack_queued_message": "You're in the queue.",
            "discord.ack_error_message": "Please try again.",
        },
        updated_by_user_id=admin.id,
        database_path=database,
    )
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["limits.max_pending_generations"] == 12
        assert active["discord.queue_size"] == 16
        assert active["discord.ack_delay_seconds"] == "3.5"
        assert active["discord.ack_processing_message"] == "Still working on it…"
        assert active["discord.ack_queued_message"] == "You're in the queue."
        assert active["discord.ack_error_message"] == "Please try again."
    finally:
        reset_runtime_settings()


def test_discord_and_queue_settings_keep_legacy_environment_fallback(tmp_path, monkeypatch):
    database = tmp_path / "runtime-discord-fallback.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_MAX_PENDING_GENERATIONS", "4")
    monkeypatch.setenv("ORINOCO_DISCORD_QUEUE_SIZE", "6")
    initialise_database(database)
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["limits.max_pending_generations"] == 4
        assert active["discord.queue_size"] == 6
        assert active["discord.ack_delay_seconds"] == "2.0"
    finally:
        reset_runtime_settings()



def test_chat_and_discord_rate_limits_override_legacy_environment(tmp_path, monkeypatch):
    database = tmp_path / "runtime-rate-limits.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_CHAT_REQUESTS_PER_MINUTE", "5")
    monkeypatch.setenv("ORINOCO_DISCORD_USER_RATE_LIMIT", "7")
    monkeypatch.setenv("ORINOCO_DISCORD_CHANNEL_RATE_LIMIT", "21")
    initialise_database(database)
    admin = create_user(
        "ratelimitadmin",
        "a-long-runtime-admin-password-123",
        role="admin",
        database_path=database,
    )
    update_application_settings(
        {
            "limits.chat_requests_per_minute": 25,
            "discord.user_rate_limit": 20,
            "discord.channel_rate_limit": 60,
        },
        updated_by_user_id=admin.id,
        database_path=database,
    )
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["limits.chat_requests_per_minute"] == 25
        assert active["discord.user_rate_limit"] == 20
        assert active["discord.channel_rate_limit"] == 60
    finally:
        reset_runtime_settings()


def test_chat_and_discord_rate_limits_use_legacy_environment_fallback(tmp_path, monkeypatch):
    database = tmp_path / "runtime-rate-limit-fallback.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_CHAT_REQUESTS_PER_MINUTE", "5")
    monkeypatch.setenv("ORINOCO_DISCORD_USER_RATE_LIMIT", "7")
    monkeypatch.setenv("ORINOCO_DISCORD_CHANNEL_RATE_LIMIT", "21")
    initialise_database(database)
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["limits.chat_requests_per_minute"] == 5
        assert active["discord.user_rate_limit"] == 7
        assert active["discord.channel_rate_limit"] == 21
    finally:
        reset_runtime_settings()



def test_security_settings_override_environment_and_validate_proxy_ranges(tmp_path, monkeypatch):
    database = tmp_path / "runtime-security-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_COOKIE_SECURE", "true")
    monkeypatch.setenv("ORINOCO_TRUSTED_PROXY_IPS", "")
    initialise_database(database)
    admin = create_user(
        "securityruntimeadmin",
        "a-long-runtime-admin-password-123",
        role="admin",
        database_path=database,
    )
    update_application_settings(
        {
            "security.cookie_secure": False,
            "security.trusted_proxy_ips": "127.0.0.1,10.20.30.0/24",
        },
        updated_by_user_id=admin.id,
        database_path=database,
    )
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["security.cookie_secure"] is False
        assert active["security.trusted_proxy_ips"] == "127.0.0.1,10.20.30.0/24"
    finally:
        reset_runtime_settings()


def test_security_settings_keep_environment_fallback(tmp_path, monkeypatch):
    database = tmp_path / "runtime-security-fallback.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_COOKIE_SECURE", "false")
    monkeypatch.setenv("ORINOCO_TRUSTED_PROXY_IPS", "127.0.0.1")
    initialise_database(database)
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["security.cookie_secure"] is False
        assert active["security.trusted_proxy_ips"] == "127.0.0.1"
    finally:
        reset_runtime_settings()

def test_fresh_install_defaults_to_non_thinking_qwen3_instruct(tmp_path, monkeypatch):
    database = tmp_path / "runtime-instruct-default.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.delenv("AI_MODEL", raising=False)
    initialise_database(database)
    reset_runtime_settings()
    try:
        active = load_runtime_settings(database_path=database)
        assert active["ai.model"] == "qwen3:4b-instruct"
        from orinoco.admin.settings_catalog import SETTINGS

        model_setting = next(setting for setting in SETTINGS if setting.key == "ai.model")
        assert "qwen3:4b-instruct" in model_setting.choices
        assert "qwen3:4b" in model_setting.choices
    finally:
        reset_runtime_settings()
