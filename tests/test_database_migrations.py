"""Tests for additive SQLite schema upgrades and forward-version protection."""

import sqlite3

import pytest

from orinoco.db import CURRENT_SCHEMA_VERSION, authenticate_user, create_user, initialise_database


def test_legacy_v1_database_is_upgraded_additively(tmp_path) -> None:
    """An early users-only database receives the later additive feature tables."""
    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute("PRAGMA user_version = 1")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        user_columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            )
        }

    assert version == CURRENT_SCHEMA_VERSION
    assert "session_version" in user_columns
    preference_columns = {row[1] for row in connection.execute("PRAGMA table_info(user_preferences)")}
    assert "language" in preference_columns
    assert {"users", "conversations", "messages", "memories", "documents", "documents_fts", "user_preferences", "assistant_persona", "used_admin_recovery_tokens", "discord_link_codes", "discord_account_links", "discord_channel_policies", "discord_conversations", "approval_requests", "approval_events", "application_settings", "hosting_monitoring_subscriptions", "action_audit_events"} <= tables


def test_newer_database_schema_is_never_downgraded_or_modified(tmp_path) -> None:
    """An older app build must refuse a database created by a newer schema."""
    database = tmp_path / "future.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA user_version = 99")

    with pytest.raises(RuntimeError, match="newer than this Orinoco build"):
        initialise_database(database)

    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 99
        tables = connection.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]

    assert tables == 0


def test_database_file_permissions_are_restricted(tmp_path) -> None:
    """SQLite persistence files should be owner-readable only on POSIX systems."""
    import os

    database = tmp_path / "private.sqlite3"
    initialise_database(database)

    if os.name == "posix":
        assert database.stat().st_mode & 0o777 == 0o600


def test_database_refuses_symbolic_link_path(tmp_path) -> None:
    """A database path must not redirect private persistence into another location."""
    target = tmp_path / "external.sqlite3"
    with sqlite3.connect(target) as connection:
        connection.execute("CREATE TABLE external_data (value TEXT)")
    link = tmp_path / "orinoco.sqlite3"
    link.symlink_to(target)

    with pytest.raises(RuntimeError, match="database path must not be a symbolic link"):
        initialise_database(link)

    with sqlite3.connect(target) as connection:
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchone()[0] == "external_data"


def test_database_parent_directory_permissions_are_restricted(tmp_path) -> None:
    """The directory holding the database and private user data is owner-only on POSIX."""
    import os

    database_dir = tmp_path / "private-data"
    database = database_dir / "orinoco.sqlite3"
    initialise_database(database)

    if os.name == "posix":
        assert database_dir.stat().st_mode & 0o777 == 0o700


def test_v5_database_upgrades_to_current_schema_without_losing_accounts(tmp_path) -> None:
    """The preference/persona migrations preserve account data from schema v5."""
    from orinoco.db import CURRENT_SCHEMA_VERSION, get_assistant_persona, get_user_preferences

    database = tmp_path / "v5-upgrade.sqlite3"
    initialise_database(database)
    user = create_user("schemafive", "a-long-test-password-123", database_path=database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE user_preferences")
        connection.execute("DROP TABLE assistant_persona")
        connection.execute("PRAGMA user_version = 5")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
    assert authenticate_user(
        "schemafive", "a-long-test-password-123", database_path=database
    ) is not None
    assert get_user_preferences(user.id, database_path=database)["voice"] == "bright"
    assert get_assistant_persona(database_path=database)["humour_level"] == 65


def test_negative_database_schema_version_is_rejected_without_modification(tmp_path) -> None:
    """A corrupt negative user_version must not be treated as a legacy database."""
    database = tmp_path / "negative.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA user_version = -1")

    with pytest.raises(RuntimeError, match="cannot be negative"):
        initialise_database(database)

    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == -1
        tables = connection.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]

    assert tables == 0


def test_database_rejects_non_regular_files(tmp_path) -> None:
    """A FIFO or device path must not be opened as the SQLite database."""
    import os

    if not hasattr(os, "mkfifo"):
        pytest.skip("Named pipes are not supported on this platform.")
    database = tmp_path / "orinoco.sqlite3"
    os.mkfifo(database)

    with pytest.raises(RuntimeError, match="regular file"):
        initialise_database(database)


def test_production_database_directory_permission_failure_is_fatal(tmp_path, monkeypatch) -> None:
    """Production must not silently continue with a publicly accessible data directory."""
    from pathlib import Path

    database = tmp_path / "private" / "orinoco.sqlite3"
    database.parent.mkdir()
    database.parent.chmod(0o755)
    monkeypatch.setenv("ORINOCO_ENV", "production")
    original_chmod = Path.chmod

    def fail_database_directory_chmod(path, mode):
        if path == database.parent:
            raise PermissionError("simulated permission failure")
        return original_chmod(path, mode)

    monkeypatch.setattr(Path, "chmod", fail_database_directory_chmod)

    with pytest.raises(RuntimeError, match="Unable to restrict permissions on the database directory"):
        initialise_database(database)


def test_production_database_file_permission_failure_is_fatal(tmp_path, monkeypatch) -> None:
    """Production must fail closed if the SQLite file cannot be made owner-only."""
    import os

    if not hasattr(os, "fchmod"):
        pytest.skip("File descriptor chmod is not supported on this platform.")
    database = tmp_path / "private" / "orinoco.sqlite3"
    database.parent.mkdir(mode=0o700)
    database.touch()
    database.chmod(0o644)
    monkeypatch.setenv("ORINOCO_ENV", "production")
    monkeypatch.setattr(
        os,
        "fchmod",
        lambda descriptor, mode: (_ for _ in ()).throw(PermissionError("simulated chmod failure")),
    )

    with pytest.raises(RuntimeError, match="Unable to restrict permissions on the database file"):
        initialise_database(database)



def test_schema_v21_adds_monitoring_capacity_and_private_notifications(tmp_path):
    database = tmp_path / "monitoring-v21.sqlite3"
    initialise_database(database)

    with sqlite3.connect(database) as connection:
        subscription_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(hosting_monitoring_subscriptions)"
            )
        }
        provider_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(hosting_monitoring_provider_state)"
            )
        }
        capacity_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(hosting_monitoring_capacity_leases)"
            )
        }
        notification_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(hosting_monitoring_notifications)"
            )
        }
        subscription_columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(hosting_monitoring_subscriptions)"
            )
        }
        version = connection.execute("PRAGMA user_version").fetchone()[0]

    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "lease_token", "lease_until", "last_claimed_at",
        "last_latency_ms", "scheduler_lag_seconds", "effective_interval_seconds",
    } <= subscription_columns
    assert {"retry_after_until", "consecutive_failures", "consecutive_incident_claims"} <= provider_columns

    assert {"lease_token", "lease_kind", "user_id", "server_identifier", "lease_until"} <= capacity_columns

    assert {"event_key", "event_type", "title", "body", "read_at"} <= notification_columns
    assert {
        "discord_delivery_token", "discord_delivery_discord_user_id", "discord_delivery_lease_until", "discord_delivered_at",
        "discord_delivery_attempts", "discord_next_delivery_at",
    } <= notification_columns
    assert {"notifications_enabled", "incident_id"} <= subscription_columns


def test_schema_v21_adds_append_only_action_audit_events(tmp_path):
    """An existing v21 database receives the additive action-history table."""
    database = tmp_path / "schema-v21-actions.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE action_audit_events")
        connection.execute("PRAGMA user_version = 21")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert "action_audit_events" in tables


def test_schema_v22_adds_action_approval_reference_column(tmp_path):
    database = tmp_path / "schema-v22-approval-ref.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX IF EXISTS idx_action_audit_approval")
        connection.execute("ALTER TABLE action_audit_events DROP COLUMN approval_id")
        connection.execute("PRAGMA user_version = 22")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(action_audit_events)")
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert "approval_id" in columns


def test_schema_v28_adds_shared_performance_samples(tmp_path):
    database = tmp_path / "schema-v27-performance.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(performance_samples)"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "timestamp", "model", "prompt_tokens", "reply_tokens", "prompt_eval_ms",
        "generation_ms", "total_model_ms", "wall_time_ms", "tokens_per_second",
        "inference_threads", "cpu_percent", "cpu_count",
    } <= columns


def test_schema_v27_adds_durable_discord_delivery_state(tmp_path):
    database = tmp_path / "schema-v27-discord-delivery.sqlite3"
    initialise_database(database)
    user = create_user("legacydelivery", "a-long-test-password-123", database_path=database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX IF EXISTS idx_hosting_monitoring_discord_delivery")
        connection.execute("DROP TABLE hosting_monitoring_notifications")
        connection.execute(
            """
            CREATE TABLE hosting_monitoring_notifications (
                notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                event_key TEXT NOT NULL CHECK (length(event_key) BETWEEN 1 AND 160),
                event_type TEXT NOT NULL CHECK (event_type IN ('incident_started', 'incident_active', 'incident_recovered')),
                title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
                body TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 500),
                created_at TEXT NOT NULL,
                read_at TEXT,
                UNIQUE(user_id, event_key)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO hosting_monitoring_notifications
                (user_id, server_identifier, event_key, event_type, title, body, created_at)
            VALUES (?, 'legacyserver', 'legacy-event', 'incident_started', 'Legacy alert', 'Legacy body', ?)
            """,
            (user.id, "2026-12-17T09:00:00+00:00"),
        )
        connection.execute("PRAGMA user_version = 27")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(hosting_monitoring_notifications)"
            )
        }
        legacy = connection.execute(
            "SELECT title, discord_delivery_attempts, discord_next_delivery_at "
            "FROM hosting_monitoring_notifications WHERE event_key = 'legacy-event'"
        ).fetchone()
    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "discord_delivery_token",
        "discord_delivery_discord_user_id",
        "discord_delivery_lease_until",
        "discord_delivered_at",
        "discord_delivery_attempts",
        "discord_next_delivery_at",
    } <= columns
    assert legacy == ("Legacy alert", 0, "")



def test_schema_v29_adds_guild_status_subscription_table(tmp_path):
    database = tmp_path / "schema-v29-discord-status.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX IF EXISTS idx_discord_server_status_due")
        connection.execute("DROP INDEX IF EXISTS idx_discord_server_status_guild")
        connection.execute("DROP INDEX IF EXISTS idx_discord_server_status_owner")
        connection.execute("DROP TABLE IF EXISTS discord_server_status_subscriptions")
        connection.execute("PRAGMA user_version = 29")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(discord_server_status_subscriptions)"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "guild_id", "channel_id", "discord_user_id", "user_id",
        "panel_account_id", "server_identifier", "message_id",
        "enabled", "next_due_at", "last_success_at", "last_state",
        "lease_token", "lease_until",
    } <= columns



def test_schema_v34_upgrade_adds_host_worker_test_centre_and_reboot_evidence(tmp_path):
    database = tmp_path / "schema-v34-host-worker.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE IF EXISTS host_worker_reboot_test_events")
        connection.execute("DROP TABLE IF EXISTS host_worker_reboot_tests")
        connection.execute("DROP TABLE IF EXISTS host_worker_heartbeat_replays")
        connection.execute("DROP TABLE host_worker_test_runs")
        for column in (
            "last_heartbeat_worker_version",
            "last_heartbeat_service_state",
            "last_heartbeat_timer_state",
            "last_heartbeat_self_check",
            "last_heartbeat_boot_id",
            "is_disposable_test",
        ):
            connection.execute(f"ALTER TABLE host_worker_hosts DROP COLUMN {column}")
        connection.execute("PRAGMA user_version = 34")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        host_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(host_worker_hosts)")
        }
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION == 39
    assert {
        "last_heartbeat_worker_version",
        "last_heartbeat_service_state",
        "last_heartbeat_timer_state",
        "last_heartbeat_self_check",
        "last_heartbeat_boot_id",
        "is_disposable_test",
    } <= host_columns
    assert {
        "host_worker_test_runs",
        "host_worker_heartbeat_replays",
        "host_worker_reboot_tests",
        "host_worker_reboot_test_events",
        "host_worker_certificate_renewals",
    } <= tables



def test_schema_v36_upgrade_adds_append_only_reboot_test_events(tmp_path):
    database = tmp_path / "schema-v36-reboot-events.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER IF EXISTS host_worker_reboot_test_events_no_update")
        connection.execute("DROP TRIGGER IF EXISTS host_worker_reboot_test_events_no_delete")
        connection.execute("DROP TABLE host_worker_reboot_test_events")
        connection.execute("PRAGMA user_version=36")

    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='host_worker_reboot_test_events'"
        ).fetchone()
        triggers = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION == 39
    assert table is not None
    assert {
        "host_worker_reboot_test_events_no_update",
        "host_worker_reboot_test_events_no_delete",
    } <= triggers


def test_schema_v33_adds_incident_bound_diagnostic_request_table(tmp_path):
    database = tmp_path / "schema-v32-diagnostic-requests.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX IF EXISTS idx_hosting_diagnostic_requests_cooldown")
        connection.execute("DROP INDEX IF EXISTS idx_hosting_diagnostic_requests_state")
        connection.execute("DROP TABLE IF EXISTS hosting_diagnostic_requests")
        connection.execute("PRAGMA user_version = 32")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(hosting_diagnostic_requests)"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "request_id", "incident_key", "tenant_user_id", "server_identifier",
        "reason", "categories_json", "state", "created_at", "expires_at",
        "delivered_at", "responded_at",
    } <= columns



def test_schema_v37_upgrade_adds_idempotent_host_worker_certificate_renewals(tmp_path):
    database = tmp_path / "schema-v37-worker-renewal.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE IF EXISTS host_worker_certificate_renewals")
        connection.execute("PRAGMA user_version = 37")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {row[1] for row in connection.execute("PRAGMA table_info(host_worker_certificate_renewals)")}
    assert version == 39
    assert columns == {
        "current_certificate_fingerprint_sha256",
        "csr_sha256",
        "new_certificate_serial_number",
        "created_at",
    }
