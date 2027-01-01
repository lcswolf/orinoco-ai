"""Small SQLite persistence foundation for Orinoco accounts."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from orinoco.auth.passwords import hash_password, verify_password

DEFAULT_DATABASE_PATH = Path(
    os.environ.get("ORINOCO_DATABASE_PATH", "/home/container/data/orinoco.sqlite3")
)


def get_database_path() -> Path:
    """Return the configured database path, resolving environment at call time."""
    return Path(os.environ.get("ORINOCO_DATABASE_PATH", str(DEFAULT_DATABASE_PATH)))


_USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
CURRENT_SCHEMA_VERSION = 39


class MemoryLimitExceeded(ValueError):
    """Raised when an account reaches its configured personal-memory allowance."""


def _max_memories_per_user() -> int:
    """Read the active administrator-configured memory count limit."""
    from orinoco.runtime_settings import get_runtime_setting

    return int(get_runtime_setting("limits.memories_per_user"))


@dataclass(frozen=True)
class User:
    """Represents the public account fields returned by persistence operations; password hashes are never included."""
    id: int
    username: str
    role: str
    active: bool
    created_at: str
    session_version: int


class AccountError(ValueError):
    """Raised when an account cannot be created or authenticated."""


def _connect(database_path: Path) -> sqlite3.Connection:
    """Open a private regular SQLite file and verify the path did not change."""
    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    production = os.environ.get("ORINOCO_ENV", "development").strip().lower() == "production"
    try:
        database_path.parent.chmod(0o700)
    except OSError as exc:
        try:
            directory_mode = stat.S_IMODE(database_path.parent.stat().st_mode)
        except OSError:
            directory_mode = 0o777
        if production and directory_mode & 0o077:
            raise RuntimeError("Unable to restrict permissions on the database directory.") from exc

    if database_path.is_symlink():
        raise RuntimeError("The Orinoco database path must not be a symbolic link.")

    flags = (
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    try:
        descriptor = os.open(database_path, flags, 0o600)
    except OSError as exc:
        if database_path.is_symlink():
            raise RuntimeError("The Orinoco database path must not be a symbolic link.") from exc
        raise

    try:
        opened_stat = os.fstat(descriptor)
        if not stat.S_ISREG(opened_stat.st_mode):
            raise RuntimeError("The Orinoco database path must refer to a regular file.")
        try:
            os.fchmod(descriptor, 0o600)
        except (AttributeError, OSError) as exc:
            if production and stat.S_IMODE(opened_stat.st_mode) & 0o077:
                raise RuntimeError("Unable to restrict permissions on the database file.") from exc

        # Keep this descriptor open while SQLite opens the path. Comparing the
        # device and inode catches a path replacement between the two open calls.
        connection = sqlite3.connect(database_path, timeout=10)
        try:
            current_stat = os.stat(database_path, follow_symlinks=False)
        except OSError:
            connection.close()
            raise
        if (
            not stat.S_ISREG(current_stat.st_mode)
            or (current_stat.st_dev, current_stat.st_ino)
            != (opened_stat.st_dev, opened_stat.st_ino)
        ):
            connection.close()
            raise RuntimeError("The database path changed while it was being opened.")

        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection
    finally:
        os.close(descriptor)


@contextmanager
def _database(database_path: Path) -> Iterator[sqlite3.Connection]:
    """Provide a transaction-scoped connection and always close it, including after errors."""
    connection = _connect(database_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialise_database(database_path: Path = DEFAULT_DATABASE_PATH) -> None:
    """Create the initial schema without overwriting existing user data."""
    with _database(database_path) as connection:
        schema_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if schema_version < 0:
            raise RuntimeError("Database schema version cannot be negative; refusing to modify it.")
        if schema_version > CURRENT_SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema version {schema_version} is newer than this Orinoco build "
                f"(supports up to {CURRENT_SCHEMA_VERSION}). Refusing to modify it."
            )
        # Schema upgrades through v8 are additive: create missing tables/indexes,
        # then add the session version column if an earlier users table lacks it.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                created_at TEXT NOT NULL,
                session_version INTEGER NOT NULL DEFAULT 1 CHECK (session_version >= 1)
            )
            """
        )
        user_columns = {row["name"] for row in connection.execute("PRAGMA table_info(users)")}
        if "session_version" not in user_columns:
            connection.execute(
                "ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1 "
                "CHECK (session_version >= 1)"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS used_admin_recovery_tokens (
                token_hash TEXT PRIMARY KEY,
                consumed_at TEXT NOT NULL
            )
            """
        )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_users_role ON users(role)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_user_updated "
            "ON conversations(user_id, updated_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_conversation "
            "ON messages(conversation_id, id)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                content TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'automatic')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_user_updated "
            "ON memories(user_id, updated_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                scope TEXT NOT NULL CHECK (scope IN ('private', 'shared')),
                original_name TEXT NOT NULL,
                stored_path TEXT NOT NULL UNIQUE,
                file_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
                sha256 TEXT NOT NULL,
                extracted_text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                CHECK (
                    (scope = 'private' AND owner_user_id IS NOT NULL)
                    OR (scope = 'shared' AND owner_user_id IS NULL)
                )
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_owner "
            "ON documents(owner_user_id, created_at DESC)"
        )
        connection.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts "
            "USING fts5(original_name, extracted_text, tokenize='unicode61')"
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS user_preferences (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                voice TEXT NOT NULL DEFAULT 'bright'
                    CHECK (voice IN ('bright', 'calm', 'professional')),
                tone TEXT NOT NULL DEFAULT 'friendly'
                    CHECK (tone IN ('friendly', 'direct', 'playful')),
                answer_detail TEXT NOT NULL DEFAULT 'balanced'
                    CHECK (answer_detail IN ('concise', 'balanced', 'detailed')),
                language TEXT NOT NULL DEFAULT 'auto'
                    CHECK (language IN ('auto', 'en', 'cy')),
                auto_save_memories INTEGER NOT NULL DEFAULT 1
                    CHECK (auto_save_memories IN (0, 1)),
                updated_at TEXT NOT NULL
            )
            """
        )
        # v7 adds a per-account opt-out for automatic memory extraction.
        preference_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(user_preferences)").fetchall()
        }
        if "auto_save_memories" not in preference_columns:
            connection.execute(
                """
                ALTER TABLE user_preferences
                ADD COLUMN auto_save_memories INTEGER NOT NULL DEFAULT 1
                    CHECK (auto_save_memories IN (0, 1))
                """
            )
        # v9 adds a per-account preferred reply language; old accounts default to automatic.
        if "language" not in preference_columns:
            connection.execute(
                """
                ALTER TABLE user_preferences
                ADD COLUMN language TEXT NOT NULL DEFAULT 'auto'
                    CHECK (language IN ('auto', 'en', 'cy'))
                """
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS assistant_persona (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                core_persona TEXT NOT NULL,
                humour_level INTEGER NOT NULL DEFAULT 65
                    CHECK (humour_level BETWEEN 0 AND 100),
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO assistant_persona
                (id, core_persona, humour_level, updated_at)
            VALUES
                (1, 'Be friendly, practical, curious and encouraging. Use British English spelling and UK-friendly examples when relevant.', 65, ?)
            """,
            (datetime.now(UTC).isoformat(),),
        )
        # v10 adds optional Discord identity links, one-time linking codes and channel policy.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_link_codes (
                code_hash TEXT PRIMARY KEY CHECK (length(code_hash) = 64),
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_link_codes_user "
            "ON discord_link_codes(user_id, expires_at)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_account_links (
                discord_user_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                linked_at TEXT NOT NULL,
                CHECK (length(discord_user_id) BETWEEN 1 AND 20)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_channel_policies (
                guild_id TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
                mode TEXT NOT NULL CHECK (mode IN ('mention_only', 'natural')),
                updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (guild_id, channel_id),
                CHECK (length(guild_id) BETWEEN 1 AND 20),
                CHECK (length(channel_id) BETWEEN 1 AND 20)
            )
            """
        )
        # v15 adds one encrypted operator-owned Discord bot credential.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_bot_credentials (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                encrypted_token TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL
            )
            """
        )
        # v16 adds named encrypted operator credentials for optional integrations.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS operator_credentials (
                credential_name TEXT PRIMARY KEY,
                encrypted_value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                CHECK (length(credential_name) BETWEEN 1 AND 64),
                CHECK (length(encrypted_value) BETWEEN 1 AND 4096)
            )
            """
        )
        # v11 adds account-private conversation continuity for Discord text channels.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_conversations (
                discord_user_id TEXT NOT NULL
                    REFERENCES discord_account_links(discord_user_id) ON DELETE CASCADE,
                guild_id TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                conversation_id INTEGER NOT NULL
                    REFERENCES conversations(id) ON DELETE CASCADE,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (discord_user_id, guild_id, channel_id),
                CHECK (length(guild_id) BETWEEN 1 AND 20),
                CHECK (length(channel_id) BETWEEN 1 AND 20)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_conversations_user "
            "ON discord_conversations(discord_user_id, updated_at DESC)"
        )
        # Isolated guest identities support public Discord chat without
        # creating customer-account links; they are hidden from the normal
        # administrator user list.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_guest_accounts (
                discord_user_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                CHECK (length(discord_user_id) BETWEEN 1 AND 20)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_guest_conversations (
                discord_user_id TEXT NOT NULL
                    REFERENCES discord_guest_accounts(discord_user_id) ON DELETE CASCADE,
                guild_id TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                conversation_id INTEGER NOT NULL
                    REFERENCES conversations(id) ON DELETE CASCADE,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (discord_user_id, guild_id, channel_id),
                CHECK (length(guild_id) BETWEEN 1 AND 20),
                CHECK (length(channel_id) BETWEEN 1 AND 20)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_guest_conversations_user "
            "ON discord_guest_conversations(discord_user_id, updated_at DESC)"
        )
        # v12 adds encrypted, account-scoped Pterodactyl Client API credentials.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_client_credentials (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                panel_origin TEXT NOT NULL,
                encrypted_token TEXT NOT NULL,
                linked_at TEXT NOT NULL
            )
            """
        )
        # v24 adds Discord-native customer Panel identities. These are deliberately
        # independent of Orinoco web users and support multiple Panel accounts per Discord user.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_pterodactyl_accounts (
                discord_user_id TEXT NOT NULL,
                panel_account_id TEXT NOT NULL CHECK (length(panel_account_id) BETWEEN 1 AND 32),
                panel_username TEXT NOT NULL CHECK (length(panel_username) BETWEEN 1 AND 32),
                panel_origin TEXT NOT NULL CHECK (length(panel_origin) BETWEEN 1 AND 512),
                encrypted_token TEXT NOT NULL CHECK (length(encrypted_token) BETWEEN 1 AND 4096),
                is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
                linked_at TEXT NOT NULL,
                last_verified_at TEXT NOT NULL,
                PRIMARY KEY (discord_user_id, panel_account_id),
                UNIQUE (panel_account_id),
                CHECK (length(discord_user_id) BETWEEN 1 AND 20)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_panel_accounts_user "
            "ON discord_pterodactyl_accounts(discord_user_id, is_default DESC, linked_at ASC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_panel_link_attempts (
                attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
                discord_user_id TEXT NOT NULL,
                attempted_at TEXT NOT NULL,
                CHECK (length(discord_user_id) BETWEEN 1 AND 20)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_panel_link_attempts_user_time "
            "ON discord_panel_link_attempts(discord_user_id, attempted_at DESC)"
        )
        # v18 adds explicit customer consent for proactive, read-only hosting monitoring.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_monitoring_subscriptions (
                subscription_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                server_name TEXT NOT NULL DEFAULT '' CHECK (length(server_name) <= 100),
                enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                interval_seconds INTEGER NOT NULL DEFAULT 600 CHECK (interval_seconds BETWEEN 600 AND 1800),
                next_due_at TEXT NOT NULL,
                last_checked_at TEXT,
                last_success_at TEXT,
                last_state TEXT NOT NULL DEFAULT 'unknown'
                    CHECK (last_state IN ('unknown', 'running', 'starting', 'stopping', 'offline')),
                failure_count INTEGER NOT NULL DEFAULT 0 CHECK (failure_count BETWEEN 0 AND 1000),
                stable_successes INTEGER NOT NULL DEFAULT 0 CHECK (stable_successes BETWEEN 0 AND 1000),
                incident_active INTEGER NOT NULL DEFAULT 0 CHECK (incident_active IN (0, 1)),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, server_identifier)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_monitoring_due "
            "ON hosting_monitoring_subscriptions(enabled, next_due_at, user_id)"
        )
        # v19 adds durable worker leases, fair customer scheduling and provider backoff.
        monitoring_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(hosting_monitoring_subscriptions)").fetchall()
        }
        for column, definition in (
            ("lease_token", "TEXT"),
            ("lease_until", "TEXT"),
            ("last_claimed_at", "TEXT"),
            ("last_latency_ms", "INTEGER CHECK (last_latency_ms IS NULL OR last_latency_ms BETWEEN 0 AND 3600000)"),
            ("scheduler_lag_seconds", "INTEGER CHECK (scheduler_lag_seconds IS NULL OR scheduler_lag_seconds BETWEEN 0 AND 604800)"),
            ("effective_interval_seconds", "INTEGER CHECK (effective_interval_seconds IS NULL OR effective_interval_seconds BETWEEN 600 AND 3600)"),
        ):
            if column not in monitoring_columns:
                connection.execute(
                    f"ALTER TABLE hosting_monitoring_subscriptions ADD COLUMN {column} {definition}"
                )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_monitoring_customer_fairness (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                last_claimed_at TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_monitoring_provider_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                retry_after_until TEXT,
                consecutive_failures INTEGER NOT NULL DEFAULT 0
                    CHECK (consecutive_failures BETWEEN 0 AND 1000),
                consecutive_incident_claims INTEGER NOT NULL DEFAULT 0
                    CHECK (consecutive_incident_claims BETWEEN 0 AND 1000),
                last_latency_ms INTEGER CHECK (last_latency_ms IS NULL OR last_latency_ms BETWEEN 0 AND 3600000),
                last_error_at TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO hosting_monitoring_provider_state
                (id, retry_after_until, consecutive_failures, last_latency_ms, last_error_at, updated_at)
            VALUES (1, NULL, 0, NULL, NULL, ?)
            """,
            (datetime.now(UTC).isoformat(),),
        )
        provider_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(hosting_monitoring_provider_state)").fetchall()
        }
        if "consecutive_incident_claims" not in provider_columns:
            connection.execute(
                "ALTER TABLE hosting_monitoring_provider_state ADD COLUMN consecutive_incident_claims INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_incident_claims BETWEEN 0 AND 1000)"
            )
        # v20 adds one shared capacity budget for scheduled and on-demand Panel calls.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_monitoring_capacity_leases (
                lease_token TEXT PRIMARY KEY,
                lease_kind TEXT NOT NULL CHECK (lease_kind IN ('scheduled', 'on_demand')),
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                lease_until TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        # v21 adds explicit private-inbox alert preferences and incident notifications.
        monitoring_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(hosting_monitoring_subscriptions)").fetchall()
        }
        if "notifications_enabled" not in monitoring_columns:
            connection.execute(
                "ALTER TABLE hosting_monitoring_subscriptions ADD COLUMN notifications_enabled INTEGER NOT NULL DEFAULT 0 CHECK (notifications_enabled IN (0, 1))"
            )
        if "incident_id" not in monitoring_columns:
            connection.execute(
                "ALTER TABLE hosting_monitoring_subscriptions ADD COLUMN incident_id TEXT"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_monitoring_notifications (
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
            "CREATE INDEX IF NOT EXISTS idx_hosting_monitoring_notifications_user "
            "ON hosting_monitoring_notifications(user_id, created_at DESC)"
        )
        notification_columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(hosting_monitoring_notifications)"
            )
        }
        for column, definition in (
            ("discord_delivery_token", "TEXT"),
            ("discord_delivery_discord_user_id", "TEXT"),
            ("discord_delivery_lease_until", "TEXT"),
            ("discord_delivered_at", "TEXT"),
            ("discord_delivery_attempts", "INTEGER NOT NULL DEFAULT 0 CHECK (discord_delivery_attempts >= 0)"),
            ("discord_next_delivery_at", "TEXT NOT NULL DEFAULT ''"),
        ):
            if column not in notification_columns:
                connection.execute(
                    f"ALTER TABLE hosting_monitoring_notifications ADD COLUMN {column} {definition}"
                )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_monitoring_discord_delivery "
            "ON hosting_monitoring_notifications(discord_delivered_at, discord_next_delivery_at, discord_delivery_lease_until, created_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_monitoring_capacity_expiry "
            "ON hosting_monitoring_capacity_leases(lease_until, lease_kind)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_monitoring_lease "
            "ON hosting_monitoring_subscriptions(enabled, next_due_at, lease_until)"
        )
        # v13 adds owner-scoped approval records and a minimal lifecycle audit.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS approval_requests (
                approval_id TEXT PRIMARY KEY,
                owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                intent_digest TEXT NOT NULL CHECK (length(intent_digest) = 64),
                intent_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('pending', 'approved', 'rejected', 'revoked', 'expired', 'consumed', 'invalidated')
                ),
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                decided_at TEXT,
                decided_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                consumed_at TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_approval_requests_owner_status "
            "ON approval_requests(owner_user_id, status, expires_at)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS approval_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                approval_id TEXT NOT NULL REFERENCES approval_requests(approval_id) ON DELETE CASCADE,
                actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                event_type TEXT NOT NULL CHECK (
                    event_type IN ('requested', 'approved', 'rejected', 'revoked', 'expired', 'consumed', 'invalidated')
                ),
                occurred_at TEXT NOT NULL,
                reason TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_approval_events_request "
            "ON approval_events(approval_id, event_id)"
        )
        # v14 adds persistent, non-secret administrator-owned application settings.
        # The application validates setting names and values before calling the
        # storage helpers; this table deliberately contains no credential fields.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS application_settings (
                setting_key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                CHECK (length(setting_key) BETWEEN 1 AND 120),
                CHECK (length(value_json) <= 8192)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS action_audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action_ref TEXT NOT NULL,
                approval_id TEXT,
                actor_user_id INTEGER,
                discord_user_id TEXT,
                server_identifier TEXT,
                operation TEXT NOT NULL,
                source TEXT NOT NULL CHECK (source IN ('discord_dm', 'discord_guild', 'admin_ui', 'system')),
                status TEXT NOT NULL CHECK (status IN (
                    'requested', 'awaiting_confirmation', 'executing', 'succeeded',
                    'failed', 'cancelled', 'rejected', 'unavailable'
                )),
                confirmation_state TEXT NOT NULL DEFAULT 'not_required'
                    CHECK (confirmation_state IN ('not_required', 'pending', 'confirmed', 'declined')),
                result_summary TEXT,
                error_code TEXT,
                verification_status TEXT NOT NULL DEFAULT 'not_checked'
                    CHECK (verification_status IN ('not_checked', 'verified', 'unverified', 'failed')),
                created_at TEXT NOT NULL
            )
            """
        )
        action_audit_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(action_audit_events)").fetchall()
        }
        if "approval_id" not in action_audit_columns:
            connection.execute("ALTER TABLE action_audit_events ADD COLUMN approval_id TEXT")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_action_audit_approval ON action_audit_events(approval_id, id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_action_audit_created ON action_audit_events(created_at DESC, id DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_action_audit_actor ON action_audit_events(actor_user_id, created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_action_audit_ref ON action_audit_events(action_ref, id)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS operational_alerts (
                alert_key TEXT PRIMARY KEY,
                alert_code TEXT NOT NULL,
                component TEXT NOT NULL,
                severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
                status TEXT NOT NULL CHECK (status IN ('active', 'recovered')),
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                last_event_at TEXT NOT NULL,
                occurrence_count INTEGER NOT NULL DEFAULT 1 CHECK (occurrence_count >= 1)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS operational_alert_acknowledgements (
                alert_key TEXT PRIMARY KEY REFERENCES operational_alerts(alert_key) ON DELETE CASCADE,
                acknowledged_by_user_id INTEGER NOT NULL REFERENCES users(id),
                acknowledged_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS operational_alert_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_key TEXT NOT NULL,
                alert_code TEXT NOT NULL,
                component TEXT NOT NULL,
                severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
                event_type TEXT NOT NULL CHECK (event_type IN ('opened', 'reminded', 'recovered')),
                occurred_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_operational_alert_events_time "
            "ON operational_alert_events(occurred_at DESC, id DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_operational_alerts_status "
            "ON operational_alerts(status, last_seen_at DESC)"
        )
        # v32 introduces Orinoco-side Host Worker inventory and one-time enrolment state.
        # These records belong in the application database, not the separately installed
        # worker package. Only token hashes are stored; raw enrolment secrets are returned
        # once to the explicitly authorised administrator and are never persisted.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_installation (
                singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                installation_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_hosts (
                host_id TEXT PRIMARY KEY,
                owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                display_name TEXT NOT NULL CHECK (length(display_name) BETWEEN 1 AND 80),
                status TEXT NOT NULL CHECK (status IN ('pending_pairing', 'paired', 'verified', 'revoked')),
                worker_id TEXT UNIQUE,
                protocol_version INTEGER,
                created_at TEXT NOT NULL,
                created_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                paired_at TEXT,
                verified_at TEXT,
                revoked_at TEXT,
                last_heartbeat_received_at TEXT,
                last_heartbeat_observed_at TEXT,
                last_heartbeat_sequence INTEGER NOT NULL DEFAULT 0 CHECK (last_heartbeat_sequence >= 0)
            )
            """
        )
        host_heartbeat_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(host_worker_hosts)").fetchall()
        }
        for column_name, declaration in (
            ("last_heartbeat_worker_version", "TEXT"),
            ("last_heartbeat_service_state", "TEXT"),
            ("last_heartbeat_timer_state", "TEXT"),
            ("last_heartbeat_self_check", "TEXT"),
            ("last_heartbeat_boot_id", "TEXT"),
            ("is_disposable_test", "INTEGER NOT NULL DEFAULT 0 CHECK (is_disposable_test IN (0, 1))"),
        ):
            if column_name not in host_heartbeat_columns:
                connection.execute(f"ALTER TABLE host_worker_hosts ADD COLUMN {column_name} {declaration}")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_hosts_owner "
            "ON host_worker_hosts(owner_user_id, created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_hosts_status "
            "ON host_worker_hosts(status, last_heartbeat_received_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_enrolments (
                token_hash TEXT PRIMARY KEY CHECK (length(token_hash) = 64),
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                installation_id TEXT NOT NULL,
                expires_at INTEGER NOT NULL CHECK (expires_at > 0),
                created_at TEXT NOT NULL,
                created_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                consumed_at INTEGER,
                revoked_at INTEGER
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_certificates (
                serial_number TEXT PRIMARY KEY CHECK (length(serial_number) BETWEEN 1 AND 50),
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                worker_id TEXT NOT NULL CHECK (length(worker_id) = 32),
                fingerprint_sha256 TEXT NOT NULL UNIQUE CHECK (length(fingerprint_sha256) = 64),
                ca_fingerprint_sha256 TEXT NOT NULL CHECK (length(ca_fingerprint_sha256) = 64),
                issued_at INTEGER NOT NULL CHECK (issued_at > 0),
                expires_at INTEGER NOT NULL CHECK (expires_at > issued_at),
                revoked_at INTEGER,
                created_by_user_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
                csr_sha256 TEXT,
                certificate_pem TEXT,
                ca_certificate_pem TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_certificates_host "
            "ON host_worker_certificates(host_id, issued_at DESC)"
        )
        certificate_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(host_worker_certificates)").fetchall()
        }
        for column_name in ("csr_sha256", "certificate_pem", "ca_certificate_pem"):
            if column_name not in certificate_columns:
                connection.execute(f"ALTER TABLE host_worker_certificates ADD COLUMN {column_name} TEXT")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_certificates_csr "
            "ON host_worker_certificates(csr_sha256)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_enrolments_host "
            "ON host_worker_enrolments(host_id, expires_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_heartbeat_replays (
                request_id TEXT PRIMARY KEY CHECK (length(request_id) = 32),
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                sequence INTEGER NOT NULL CHECK (sequence > 0),
                received_at INTEGER NOT NULL CHECK (received_at > 0),
                UNIQUE(host_id, sequence)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_heartbeat_replays_time "
            "ON host_worker_heartbeat_replays(received_at)"
        )
        # v35 stores bounded heartbeat health fields and correlated Test Centre evidence.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_test_runs (
                run_id TEXT PRIMARY KEY CHECK (length(run_id) = 36),
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                actor_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                correlation_id TEXT NOT NULL UNIQUE CHECK (length(correlation_id) = 36),
                status TEXT NOT NULL CHECK (status IN ('passed', 'failed')),
                started_at TEXT NOT NULL,
                completed_at TEXT NOT NULL,
                results_json TEXT NOT NULL CHECK (length(results_json) <= 16384)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_test_runs_host "
            "ON host_worker_test_runs(host_id, completed_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_reboot_tests (
                test_id TEXT PRIMARY KEY CHECK (length(test_id) = 36),
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                actor_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                baseline_boot_id TEXT NOT NULL CHECK (length(baseline_boot_id) = 36),
                baseline_sequence INTEGER NOT NULL CHECK (baseline_sequence > 0),
                started_at TEXT NOT NULL,
                expires_at INTEGER NOT NULL CHECK (expires_at > 0),
                completed_at TEXT,
                status TEXT NOT NULL CHECK (status IN ('pending', 'passed', 'failed', 'expired')),
                result_json TEXT CHECK (result_json IS NULL OR length(result_json) <= 4096)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_reboot_test_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                test_id TEXT NOT NULL REFERENCES host_worker_reboot_tests(test_id) ON DELETE RESTRICT,
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                actor_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                event_type TEXT NOT NULL CHECK (event_type IN ('started', 'passed', 'failed', 'expired')),
                occurred_at TEXT NOT NULL,
                details_json TEXT CHECK (details_json IS NULL OR length(details_json) <= 4096)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_reboot_test_events_test "
            "ON host_worker_reboot_test_events(test_id, event_id)"
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS host_worker_reboot_test_events_no_update
            BEFORE UPDATE ON host_worker_reboot_test_events
            BEGIN
                SELECT RAISE(ABORT, 'Host Worker reboot test events are append-only');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS host_worker_reboot_test_events_no_delete
            BEFORE DELETE ON host_worker_reboot_test_events
            BEGIN
                SELECT RAISE(ABORT, 'Host Worker reboot test events are append-only');
            END
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_reboot_tests_host "
            "ON host_worker_reboot_tests(host_id, started_at DESC)"
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_host_worker_reboot_tests_pending "
            "ON host_worker_reboot_tests(host_id) WHERE status='pending'"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                actor_user_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
                actor_type TEXT NOT NULL CHECK (actor_type IN ('admin', 'worker', 'system')),
                event_type TEXT NOT NULL CHECK (event_type IN (
                    'host_created', 'pairing_token_issued', 'pairing_token_revoked',
                    'host_revoked', 'worker_paired', 'worker_verified', 'heartbeat_received',
                    'certificate_issued', 'certificate_rotated', 'certificate_revoked'
                )),
                occurred_at TEXT NOT NULL,
                request_id TEXT,
                reason_code TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_events_host "
            "ON host_worker_events(host_id, event_id DESC)"
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS host_worker_events_no_update
            BEFORE UPDATE ON host_worker_events
            BEGIN
                SELECT RAISE(ABORT, 'Host Worker events are append-only');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS host_worker_events_no_delete
            BEFORE DELETE ON host_worker_events
            BEGIN
                SELECT RAISE(ABORT, 'Host Worker events are append-only');
            END
            """
        )
        # v27 shares bounded, privacy-safe inference measurements between workers.
        # v29 adds the selected generation budget without storing prompts or replies.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS performance_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL, model TEXT, prompt_tokens INTEGER,
                reply_tokens INTEGER, prompt_eval_ms REAL, generation_ms REAL,
                total_model_ms REAL, wall_time_ms REAL, tokens_per_second REAL,
                inference_threads INTEGER, cpu_percent REAL, cpu_count INTEGER,
                effort TEXT, effort_reason TEXT, effort_downgraded INTEGER,
                generation_token_budget INTEGER
            )
            """
        )
        performance_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(performance_samples)")
        }
        for column, declaration in (
            ("effort", "TEXT"),
            ("effort_reason", "TEXT"),
            ("effort_downgraded", "INTEGER"),
            ("generation_token_budget", "INTEGER"),
        ):
            if column not in performance_columns:
                connection.execute(f"ALTER TABLE performance_samples ADD COLUMN {column} {declaration}")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_performance_samples_time "
            "ON performance_samples(timestamp DESC, id DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_server_status_subscriptions (
                subscription_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL CHECK (length(guild_id) BETWEEN 17 AND 20),
                channel_id TEXT NOT NULL CHECK (length(channel_id) BETWEEN 17 AND 20),
                discord_user_id TEXT NOT NULL
                    REFERENCES discord_account_links(discord_user_id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                panel_account_id TEXT NOT NULL CHECK (length(panel_account_id) BETWEEN 1 AND 20),
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                server_name TEXT NOT NULL DEFAULT '' CHECK (length(server_name) <= 100),
                message_id TEXT CHECK (message_id IS NULL OR length(message_id) BETWEEN 17 AND 20),
                enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                interval_seconds INTEGER NOT NULL DEFAULT 300 CHECK (interval_seconds = 300),
                effective_interval_seconds INTEGER NOT NULL DEFAULT 300
                    CHECK (effective_interval_seconds BETWEEN 300 AND 3600),
                next_due_at TEXT NOT NULL,
                last_checked_at TEXT,
                last_claimed_at TEXT,
                last_success_at TEXT,
                last_success_state TEXT NOT NULL DEFAULT 'unknown'
                    CHECK (last_success_state IN ('unknown', 'online', 'offline')),
                last_state TEXT NOT NULL DEFAULT 'unknown'
                    CHECK (last_state IN ('unknown', 'online', 'offline', 'inconclusive')),
                failure_count INTEGER NOT NULL DEFAULT 0 CHECK (failure_count BETWEEN 0 AND 1000),
                stable_successes INTEGER NOT NULL DEFAULT 0 CHECK (stable_successes BETWEEN 0 AND 1000),
                lease_token TEXT,
                lease_until TEXT,
                last_latency_ms INTEGER CHECK (last_latency_ms IS NULL OR last_latency_ms BETWEEN 0 AND 3600000),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(guild_id, channel_id, discord_user_id, panel_account_id, server_identifier)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_server_status_due "
            "ON discord_server_status_subscriptions(enabled, next_due_at, lease_until)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_server_status_guild "
            "ON discord_server_status_subscriptions(guild_id, channel_id, enabled)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_server_status_owner "
            "ON discord_server_status_subscriptions(discord_user_id, user_id, guild_id)"
        )
        # v31 stores scoped, revocable approvals for enhanced diagnostics.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_diagnostic_approvals (
                approval_id TEXT PRIMARY KEY CHECK (length(approval_id) BETWEEN 16 AND 128),
                tenant_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                actor_type TEXT NOT NULL CHECK (actor_type IN ('owner', 'staff')),
                approver_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
                categories_json TEXT NOT NULL,
                approved_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                created_at TEXT NOT NULL,
                CHECK (expires_at > approved_at)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_diagnostic_approvals_scope "
            "ON hosting_diagnostic_approvals(tenant_user_id, server_identifier, expires_at, revoked_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_diagnostic_approvals_approver "
            "ON hosting_diagnostic_approvals(approver_user_id, created_at DESC)"
        )
        # v33-v34 add explicit tenant-scoped Discord staff grants and content-free audit.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_staff_grants (
                grant_id TEXT PRIMARY KEY,
                discord_user_id TEXT NOT NULL CHECK (length(discord_user_id) BETWEEN 1 AND 20),
                tenant_id TEXT NOT NULL CHECK (length(tenant_id) BETWEEN 1 AND 64),
                role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'staff')),
                scope TEXT NOT NULL CHECK (scope IN ('all', 'selected', 'delegated')),
                resource_ids_json TEXT NOT NULL CHECK (length(resource_ids_json) <= 8192),
                capabilities_json TEXT NOT NULL CHECK (length(capabilities_json) <= 8192),
                granted_by_admin_user_id INTEGER NOT NULL REFERENCES users(id),
                reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
                created_at TEXT NOT NULL,
                expires_at TEXT,
                revoked_at TEXT,
                CHECK (
                    (scope = 'all' AND resource_ids_json = '[]')
                    OR (scope IN ('selected', 'delegated') AND resource_ids_json <> '[]')
                )
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_staff_grants_actor "
            "ON discord_staff_grants(discord_user_id, tenant_id, revoked_at, expires_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_staff_grants_tenant "
            "ON discord_staff_grants(tenant_id, scope, revoked_at)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_staff_grant_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                grant_id TEXT NOT NULL,
                actor_admin_user_id INTEGER NOT NULL REFERENCES users(id),
                event_type TEXT NOT NULL CHECK (event_type IN ('created', 'revoked')),
                reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
                occurred_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_staff_grant_events "
            "ON discord_staff_grant_events(grant_id, event_id)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_staff_access_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                discord_user_id TEXT NOT NULL CHECK (length(discord_user_id) BETWEEN 1 AND 20),
                guild_id TEXT CHECK (guild_id IS NULL OR length(guild_id) BETWEEN 1 AND 20),
                command_name TEXT NOT NULL CHECK (length(command_name) BETWEEN 1 AND 64),
                capability TEXT NOT NULL CHECK (length(capability) BETWEEN 1 AND 64),
                tenant_id TEXT CHECK (tenant_id IS NULL OR length(tenant_id) BETWEEN 1 AND 20),
                server_identifier TEXT CHECK (server_identifier IS NULL OR length(server_identifier) BETWEEN 1 AND 64),
                outcome TEXT NOT NULL CHECK (outcome IN ('allowed', 'denied', 'error')),
                reason_code TEXT NOT NULL CHECK (length(reason_code) BETWEEN 1 AND 80),
                occurred_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_staff_access_actor "
            "ON discord_staff_access_events(discord_user_id, occurred_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_staff_access_tenant "
            "ON discord_staff_access_events(tenant_id, occurred_at DESC)"
        )
        # v34 also carries incident-bound enhanced-diagnostics request state.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_diagnostic_requests (
                request_id TEXT PRIMARY KEY CHECK (length(request_id) BETWEEN 16 AND 128),
                incident_key TEXT NOT NULL CHECK (length(incident_key) BETWEEN 1 AND 128),
                tenant_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
                categories_json TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN (
                    'pending_delivery', 'delivered', 'approved', 'declined',
                    'staff_help_requested', 'delivery_failed', 'expired'
                )),
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                delivered_at TEXT,
                responded_at TEXT,
                UNIQUE (tenant_user_id, server_identifier, incident_key),
                CHECK (expires_at > created_at)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_diagnostic_requests_cooldown "
            "ON hosting_diagnostic_requests(tenant_user_id, server_identifier, created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_diagnostic_requests_state "
            "ON hosting_diagnostic_requests(state, expires_at)"
        )
        # v32 introduces Orinoco-side Host Worker inventory and one-time enrolment state.
        # These records belong in the application database, not the separately installed
        # worker package. Only token hashes are stored; raw enrolment secrets are returned
        # once to the explicitly authorised administrator and are never persisted.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_installation (
                singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                installation_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_hosts (
                host_id TEXT PRIMARY KEY,
                owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                display_name TEXT NOT NULL CHECK (length(display_name) BETWEEN 1 AND 80),
                status TEXT NOT NULL CHECK (status IN ('pending_pairing', 'paired', 'verified', 'revoked')),
                worker_id TEXT UNIQUE,
                protocol_version INTEGER,
                created_at TEXT NOT NULL,
                created_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                paired_at TEXT,
                verified_at TEXT,
                revoked_at TEXT,
                last_heartbeat_received_at TEXT,
                last_heartbeat_observed_at TEXT,
                last_heartbeat_sequence INTEGER NOT NULL DEFAULT 0 CHECK (last_heartbeat_sequence >= 0)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_hosts_owner "
            "ON host_worker_hosts(owner_user_id, created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_hosts_status "
            "ON host_worker_hosts(status, last_heartbeat_received_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_enrolments (
                token_hash TEXT PRIMARY KEY CHECK (length(token_hash) = 64),
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                installation_id TEXT NOT NULL,
                expires_at INTEGER NOT NULL CHECK (expires_at > 0),
                created_at TEXT NOT NULL,
                created_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                consumed_at INTEGER,
                revoked_at INTEGER
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_enrolments_host "
            "ON host_worker_enrolments(host_id, expires_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id) ON DELETE RESTRICT,
                actor_user_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
                actor_type TEXT NOT NULL CHECK (actor_type IN ('admin', 'worker', 'system')),
                event_type TEXT NOT NULL CHECK (event_type IN (
                    'host_created', 'pairing_token_issued', 'pairing_token_revoked',
                    'host_revoked', 'worker_paired', 'worker_verified', 'heartbeat_received',
                    'certificate_issued', 'certificate_rotated', 'certificate_revoked'
                )),
                occurred_at TEXT NOT NULL,
                request_id TEXT,
                reason_code TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_host_worker_events_host "
            "ON host_worker_events(host_id, event_id DESC)"
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS host_worker_events_no_update
            BEFORE UPDATE ON host_worker_events
            BEGIN
                SELECT RAISE(ABORT, 'Host Worker events are append-only');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS host_worker_events_no_delete
            BEFORE DELETE ON host_worker_events
            BEGIN
                SELECT RAISE(ABORT, 'Host Worker events are append-only');
            END
            """
        )
        # v27 shares bounded, privacy-safe inference measurements between workers.
        # v29 adds the selected generation budget without storing prompts or replies.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS performance_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL, model TEXT, prompt_tokens INTEGER,
                reply_tokens INTEGER, prompt_eval_ms REAL, generation_ms REAL,
                total_model_ms REAL, wall_time_ms REAL, tokens_per_second REAL,
                inference_threads INTEGER, cpu_percent REAL, cpu_count INTEGER,
                effort TEXT, effort_reason TEXT, effort_downgraded INTEGER,
                generation_token_budget INTEGER
            )
            """
        )
        performance_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(performance_samples)")
        }
        for column, declaration in (
            ("effort", "TEXT"),
            ("effort_reason", "TEXT"),
            ("effort_downgraded", "INTEGER"),
            ("generation_token_budget", "INTEGER"),
        ):
            if column not in performance_columns:
                connection.execute(f"ALTER TABLE performance_samples ADD COLUMN {column} {declaration}")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_performance_samples_time "
            "ON performance_samples(timestamp DESC, id DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_server_status_subscriptions (
                subscription_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL CHECK (length(guild_id) BETWEEN 17 AND 20),
                channel_id TEXT NOT NULL CHECK (length(channel_id) BETWEEN 17 AND 20),
                discord_user_id TEXT NOT NULL
                    REFERENCES discord_account_links(discord_user_id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                panel_account_id TEXT NOT NULL CHECK (length(panel_account_id) BETWEEN 1 AND 20),
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                server_name TEXT NOT NULL DEFAULT '' CHECK (length(server_name) <= 100),
                message_id TEXT CHECK (message_id IS NULL OR length(message_id) BETWEEN 17 AND 20),
                enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                interval_seconds INTEGER NOT NULL DEFAULT 300 CHECK (interval_seconds = 300),
                effective_interval_seconds INTEGER NOT NULL DEFAULT 300
                    CHECK (effective_interval_seconds BETWEEN 300 AND 3600),
                next_due_at TEXT NOT NULL,
                last_checked_at TEXT,
                last_claimed_at TEXT,
                last_success_at TEXT,
                last_success_state TEXT NOT NULL DEFAULT 'unknown'
                    CHECK (last_success_state IN ('unknown', 'online', 'offline')),
                last_state TEXT NOT NULL DEFAULT 'unknown'
                    CHECK (last_state IN ('unknown', 'online', 'offline', 'inconclusive')),
                failure_count INTEGER NOT NULL DEFAULT 0 CHECK (failure_count BETWEEN 0 AND 1000),
                stable_successes INTEGER NOT NULL DEFAULT 0 CHECK (stable_successes BETWEEN 0 AND 1000),
                lease_token TEXT,
                lease_until TEXT,
                last_latency_ms INTEGER CHECK (last_latency_ms IS NULL OR last_latency_ms BETWEEN 0 AND 3600000),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(guild_id, channel_id, discord_user_id, panel_account_id, server_identifier)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_server_status_due "
            "ON discord_server_status_subscriptions(enabled, next_due_at, lease_until)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_server_status_guild "
            "ON discord_server_status_subscriptions(guild_id, channel_id, enabled)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_discord_server_status_owner "
            "ON discord_server_status_subscriptions(discord_user_id, user_id, guild_id)"
        )
        # v31 stores scoped, revocable approvals for enhanced diagnostics.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS hosting_diagnostic_approvals (
                approval_id TEXT PRIMARY KEY CHECK (length(approval_id) BETWEEN 16 AND 128),
                tenant_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                actor_type TEXT NOT NULL CHECK (actor_type IN ('owner', 'staff')),
                approver_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
                categories_json TEXT NOT NULL,
                approved_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                created_at TEXT NOT NULL,
                CHECK (expires_at > approved_at)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_diagnostic_approvals_scope "
            "ON hosting_diagnostic_approvals(tenant_user_id, server_identifier, expires_at, revoked_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_hosting_diagnostic_approvals_approver "
            "ON hosting_diagnostic_approvals(approver_user_id, created_at DESC)"
        )
        # v35 on the mainline stores only bounded, tenant-scoped diagnostic evidence envelopes.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS diagnostic_evidence_bundles (
                bundle_id TEXT PRIMARY KEY CHECK (length(bundle_id) BETWEEN 16 AND 64),
                tenant_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                server_identifier TEXT NOT NULL CHECK (length(server_identifier) BETWEEN 1 AND 64),
                correlation_id TEXT NOT NULL CHECK (length(correlation_id) = 32),
                schema_version INTEGER NOT NULL CHECK (schema_version = 1),
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                payload_json TEXT NOT NULL CHECK (length(payload_json) <= 65536),
                UNIQUE (tenant_user_id, server_identifier, correlation_id),
                CHECK (expires_at > created_at)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_diagnostic_evidence_scope "
            "ON diagnostic_evidence_bundles(tenant_user_id, server_identifier, created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_diagnostic_evidence_expiry "
            "ON diagnostic_evidence_bundles(expires_at)"
        )
        # v38 stores idempotent mTLS certificate renewal requests separately
        # from initial enrolment CSRs. A worker may retry a renewal after losing
        # the response; the current certificate fingerprint scopes that retry.
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS host_worker_certificate_renewals (
                current_certificate_fingerprint_sha256 TEXT NOT NULL,
                csr_sha256 TEXT NOT NULL,
                new_certificate_serial_number TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                PRIMARY KEY (current_certificate_fingerprint_sha256, csr_sha256),
                FOREIGN KEY (new_certificate_serial_number)
                    REFERENCES host_worker_certificates(serial_number) ON DELETE RESTRICT
            )
            """
        )
        if schema_version < CURRENT_SCHEMA_VERSION:
            connection.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION}")
    try:
        database_path.chmod(0o600)
    except OSError:
        # The container directory is private; some mounted filesystems do not
        # support chmod. Deployment checks will verify permissions separately.
        pass


def _release_hosting_monitoring_capacity_leases(
    connection: sqlite3.Connection,
    user_id: int,
) -> int:
    """Release only scheduled monitoring leases, preserving other shared capacity reservations."""
    tokens = [
        str(row["lease_token"])
        for row in connection.execute(
            """
            SELECT lease_token FROM hosting_monitoring_subscriptions
            WHERE user_id = ? AND lease_token IS NOT NULL
            """,
            (user_id,),
        ).fetchall()
    ]
    released = 0
    for token in tokens:
        cursor = connection.execute(
            "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
            (token,),
        )
        released += cursor.rowcount
    return released


def enable_discord_server_status_subscription(
    *,
    discord_user_id: str,
    user_id: int,
    guild_id: str,
    channel_id: str,
    panel_account_id: str,
    server_identifier: str,
    server_name: str = "",
    initial_state: str = "unknown",
    initial_latency_ms: int | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Persist one customer's explicit consent to publish a selected server in one guild."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    guild_id, channel_id = _validate_discord_channel_ids(guild_id, channel_id)
    panel_account_id = _validate_panel_account_id(panel_account_id)
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id < 1:
        raise ValueError("A valid linked customer account is required.")
    if not isinstance(server_identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
        raise ValueError("Invalid server identifier.")
    if not isinstance(server_name, str):
        server_name = ""
    server_name = re.sub(r"[\x00-\x1f\x7f]+", " ", server_name).strip()[:100]
    if not isinstance(initial_state, str) or initial_state not in {"unknown", "online", "offline", "inconclusive"}:
        raise ValueError("Invalid initial server status.")
    if initial_latency_ms is not None and (
        isinstance(initial_latency_ms, bool)
        or not isinstance(initial_latency_ms, int)
        or not 0 <= initial_latency_ms <= 3600000
    ):
        raise ValueError("Initial status latency is outside the supported range.")
    initial_success = initial_state in {"online", "offline"}
    initial_checked_at = None if initial_state == "unknown" else datetime.now(UTC).isoformat()
    initial_success_at = initial_checked_at if initial_success else None
    initial_success_state = initial_state if initial_success else "unknown"
    initial_stable_successes = 1 if initial_success else 0
    initial_latency = initial_latency_ms if initial_success else None

    now = datetime.now(UTC)
    now_text = now.isoformat()
    stagger = int.from_bytes(
        hashlib.sha256(
            f"{guild_id}:{channel_id}:{discord_user_id}:{panel_account_id}:{server_identifier}".encode("utf-8")
        ).digest()[:4],
        "big",
    ) % 300
    next_due = (now + timedelta(seconds=300 + stagger)).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        account = connection.execute(
            """
            SELECT u.active
            FROM users u
            JOIN discord_account_links l ON l.user_id = u.id
            JOIN discord_pterodactyl_accounts p ON p.discord_user_id = l.discord_user_id
            WHERE u.id = ? AND l.discord_user_id = ?
              AND p.panel_account_id = ?
            """,
            (user_id, discord_user_id, panel_account_id),
        ).fetchone()
        if account is None or not bool(account["active"]):
            raise DiscordPanelAccountError(
                "The linked customer or Game Panel account is no longer available."
            )
        existing = connection.execute(
            """
            SELECT enabled FROM discord_server_status_subscriptions
            WHERE guild_id = ? AND channel_id = ? AND discord_user_id = ?
              AND panel_account_id = ? AND server_identifier = ?
            """,
            (guild_id, channel_id, discord_user_id, panel_account_id, server_identifier),
        ).fetchone()
        if existing is not None and bool(existing["enabled"]):
            raise ValueError("A status post is already active for this server in this channel.")
        connection.execute(
            """
            INSERT INTO discord_server_status_subscriptions (
                guild_id, channel_id, discord_user_id, user_id, panel_account_id,
                server_identifier, server_name, enabled, interval_seconds,
                effective_interval_seconds, next_due_at, last_checked_at,
                last_success_at, last_success_state, last_state, failure_count,
                stable_successes, last_latency_ms, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 300, 300, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
            ON CONFLICT(guild_id, channel_id, discord_user_id, panel_account_id, server_identifier)
            DO UPDATE SET
                server_name = excluded.server_name,
                enabled = 1,
                next_due_at = excluded.next_due_at,
                last_checked_at = excluded.last_checked_at,
                last_claimed_at = NULL,
                last_success_at = excluded.last_success_at,
                last_success_state = excluded.last_success_state,
                last_state = excluded.last_state,
                effective_interval_seconds = 300,
                lease_token = NULL,
                lease_until = NULL,
                last_latency_ms = excluded.last_latency_ms,
                failure_count = 0,
                stable_successes = excluded.stable_successes,
                updated_at = excluded.updated_at
            """,
            (
                guild_id, channel_id, discord_user_id, user_id, panel_account_id,
                server_identifier, server_name, next_due, initial_checked_at,
                initial_success_at, initial_success_state, initial_state,
                initial_stable_successes, initial_latency, now_text, now_text,
            ),
        )
        row = connection.execute(
            """
            SELECT subscription_id, guild_id, channel_id, discord_user_id, user_id,
                   panel_account_id, server_identifier, server_name, message_id,
                   enabled, interval_seconds, effective_interval_seconds, next_due_at,
                   last_checked_at, last_success_at, last_success_state,
                   last_state, failure_count, stable_successes, last_latency_ms
            FROM discord_server_status_subscriptions
            WHERE guild_id = ? AND channel_id = ? AND discord_user_id = ?
              AND panel_account_id = ? AND server_identifier = ?
            """,
            (guild_id, channel_id, discord_user_id, panel_account_id, server_identifier),
        ).fetchone()
    return dict(row)


def list_discord_server_status_subscriptions(
    *,
    discord_user_id: str,
    guild_id: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """List only the caller's own status posts in the specified guild."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    guild_id = _validate_discord_snowflake(guild_id)
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT subscription_id, guild_id, channel_id, discord_user_id, user_id,
                   panel_account_id, server_identifier, server_name, message_id,
                   enabled, interval_seconds, effective_interval_seconds, next_due_at,
                   last_checked_at, last_success_at, last_state, failure_count,
                   stable_successes, last_latency_ms
            FROM discord_server_status_subscriptions
            WHERE discord_user_id = ? AND guild_id = ?
            ORDER BY channel_id, server_name COLLATE NOCASE, server_identifier
            """,
            (discord_user_id, guild_id),
        ).fetchall()
    return [dict(row) for row in rows]


def set_discord_server_status_message(
    *,
    subscription_id: int,
    discord_user_id: str,
    guild_id: str,
    message_id: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Attach the one Discord status message after it has been created by the publisher."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    guild_id = _validate_discord_snowflake(guild_id)
    message_id = _validate_discord_snowflake(message_id)
    if isinstance(subscription_id, bool) or not isinstance(subscription_id, int) or subscription_id < 1:
        raise ValueError("Invalid status subscription.")
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET message_id = ?, updated_at = ?
            WHERE subscription_id = ? AND discord_user_id = ? AND guild_id = ? AND enabled = 1
            """,
            (message_id, datetime.now(UTC).isoformat(), subscription_id, discord_user_id, guild_id),
        )
    return cursor.rowcount == 1


def disable_discord_server_status_subscription(
    *,
    subscription_id: int,
    discord_user_id: str,
    guild_id: str,
    expected_lease_token: str | None = None,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revoke consent and release only the corresponding shared Panel capacity lease."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    guild_id = _validate_discord_snowflake(guild_id)
    if isinstance(subscription_id, bool) or not isinstance(subscription_id, int) or subscription_id < 1:
        raise ValueError("Invalid status subscription.")
    current = now or datetime.now(UTC)
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("A timezone-aware revocation time is required.")
    now_text = current.astimezone(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        if expected_lease_token is not None:
            if not isinstance(expected_lease_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", expected_lease_token):
                raise ValueError("Invalid status lease token.")
            cursor = connection.execute(
                """
                UPDATE discord_server_status_subscriptions
                SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
                WHERE subscription_id = ? AND discord_user_id = ? AND guild_id = ?
                  AND enabled = 1 AND lease_token = ? AND lease_until > ?
                """,
                (now_text, subscription_id, discord_user_id, guild_id, expected_lease_token, now_text),
            )
            if cursor.rowcount == 1:
                connection.execute(
                    "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
                    (expected_lease_token,),
                )
        else:
            row = connection.execute(
                """
                SELECT lease_token FROM discord_server_status_subscriptions
                WHERE subscription_id = ? AND discord_user_id = ? AND guild_id = ? AND enabled = 1
                """,
                (subscription_id, discord_user_id, guild_id),
            ).fetchone()
            cursor = connection.execute(
                """
                UPDATE discord_server_status_subscriptions
                SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
                WHERE subscription_id = ? AND discord_user_id = ? AND guild_id = ? AND enabled = 1
                """,
                (now_text, subscription_id, discord_user_id, guild_id),
            )
            if cursor.rowcount == 1 and row is not None and row["lease_token"]:
                connection.execute(
                    "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
                    (str(row["lease_token"]),),
                )
    return cursor.rowcount == 1


def disable_discord_server_status_for_panel_account(
    discord_user_id: str,
    panel_account_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Stop guild status posts immediately when a customer unlinks a Panel account."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    panel_account_id = _validate_panel_account_id(panel_account_id)
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        tokens = [
            str(row["lease_token"])
            for row in connection.execute(
                """
                SELECT lease_token FROM discord_server_status_subscriptions
                WHERE discord_user_id = ? AND panel_account_id = ? AND enabled = 1
                  AND lease_token IS NOT NULL
                """,
                (discord_user_id, panel_account_id),
            ).fetchall()
        ]
        cursor = connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE discord_user_id = ? AND panel_account_id = ? AND enabled = 1
            """,
            (datetime.now(UTC).isoformat(), discord_user_id, panel_account_id),
        )
        for token in tokens:
            connection.execute(
                "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
                (token,),
            )
    return cursor.rowcount


def claim_due_discord_server_status_subscriptions(
    *,
    now: datetime | None = None,
    lease_seconds: int = 90,
    limit: int = 4,
    max_concurrency: int = 2,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Claim a fair, globally bounded batch of due guild status posts."""
    current = now or datetime.now(UTC)
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("A timezone-aware claim time is required.")
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 10 <= lease_seconds <= 300:
        raise ValueError("Status lease duration must be between 10 and 300 seconds.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 32:
        raise ValueError("Status claim limit must be between 1 and 32.")
    if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or not 1 <= max_concurrency <= 8:
        raise ValueError("Status concurrency must be between 1 and 8.")
    now_text = current.astimezone(UTC).isoformat()
    lease_until = (current.astimezone(UTC) + timedelta(seconds=lease_seconds)).isoformat()
    claimed: list[dict[str, object]] = []

    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        # A crash between opt-in and storing the first Discord message must
        # not leave a permanently enabled, unpublishable subscription.
        pending_setup_cutoff = (
            current.astimezone(UTC) - timedelta(minutes=10)
        ).isoformat()
        connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE enabled = 1 AND message_id IS NULL AND updated_at <= ?
            """,
            (now_text, pending_setup_cutoff),
        )
        # Release shared Panel capacity before revoking subscriptions whose
        # Discord identity, active Orinoco account or Panel link has disappeared.
        connection.execute(
            """
            DELETE FROM hosting_monitoring_capacity_leases
            WHERE lease_token IN (
                SELECT s.lease_token
                FROM discord_server_status_subscriptions s
                WHERE s.enabled = 1 AND s.lease_token IS NOT NULL AND (
                    NOT EXISTS (
                        SELECT 1 FROM users u
                        JOIN discord_account_links l ON l.user_id = u.id
                        WHERE u.id = s.user_id AND u.active = 1
                          AND l.discord_user_id = s.discord_user_id
                    )
                    OR NOT EXISTS (
                        SELECT 1 FROM discord_pterodactyl_accounts p
                        WHERE p.discord_user_id = s.discord_user_id
                          AND p.panel_account_id = s.panel_account_id
                    )
                )
            )
            """
        )
        connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE enabled = 1 AND (
                NOT EXISTS (
                    SELECT 1
                    FROM users u
                    JOIN discord_account_links l ON l.user_id = u.id
                    WHERE u.id = discord_server_status_subscriptions.user_id
                      AND u.active = 1
                      AND l.discord_user_id = discord_server_status_subscriptions.discord_user_id
                )
                OR NOT EXISTS (
                    SELECT 1 FROM discord_pterodactyl_accounts p
                    WHERE p.discord_user_id = discord_server_status_subscriptions.discord_user_id
                      AND p.panel_account_id = discord_server_status_subscriptions.panel_account_id
                )
            )
            """,
            (now_text,),
        )
        connection.execute(
            "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_until <= ?",
            (now_text,),
        )
        provider = connection.execute(
            "SELECT retry_after_until FROM hosting_monitoring_provider_state WHERE id = 1"
        ).fetchone()
        if provider is not None and provider["retry_after_until"]:
            try:
                retry_until = datetime.fromisoformat(str(provider["retry_after_until"]))
            except ValueError:
                retry_until = None
            if retry_until is not None and retry_until.tzinfo is not None and retry_until > current.astimezone(UTC):
                return []
        active_count = connection.execute(
            "SELECT COUNT(*) FROM hosting_monitoring_capacity_leases WHERE lease_until > ?",
            (now_text,),
        ).fetchone()[0]
        slots = min(limit, max(0, max_concurrency - int(active_count or 0)))
        if slots <= 0:
            return []
        active_users = {
            int(row[0])
            for row in connection.execute(
                """
                SELECT DISTINCT user_id FROM hosting_monitoring_capacity_leases
                WHERE lease_until > ?
                """,
                (now_text,),
            ).fetchall()
        }
        rows = connection.execute(
            """
            SELECT s.*
            FROM discord_server_status_subscriptions s
            JOIN users u ON u.id = s.user_id AND u.active = 1
            JOIN discord_account_links l
              ON l.discord_user_id = s.discord_user_id AND l.user_id = s.user_id
            JOIN discord_pterodactyl_accounts p
              ON p.discord_user_id = s.discord_user_id
             AND p.panel_account_id = s.panel_account_id
            WHERE s.enabled = 1
              AND s.message_id IS NOT NULL
              AND s.next_due_at <= ?
              AND (s.lease_until IS NULL OR s.lease_until <= ?)
              AND NOT EXISTS (
                  SELECT 1 FROM hosting_monitoring_capacity_leases active
                  WHERE active.user_id = s.user_id
                    AND active.lease_until > ?
              )
            ORDER BY
              CASE WHEN s.last_claimed_at IS NULL THEN 0 ELSE 1 END,
              s.last_claimed_at ASC,
              s.next_due_at ASC,
              s.subscription_id ASC
            LIMIT 256
            """,
            (now_text, now_text, now_text),
        ).fetchall()
        for row in rows:
            user_id = int(row["user_id"])
            if user_id in active_users:
                continue
            token = secrets.token_urlsafe(24)
            cursor = connection.execute(
                """
                UPDATE discord_server_status_subscriptions
                SET lease_token = ?, lease_until = ?, last_claimed_at = ?, updated_at = ?
                WHERE subscription_id = ? AND enabled = 1
                  AND (lease_until IS NULL OR lease_until <= ?)
                """,
                (
                    token, lease_until, now_text, now_text,
                    int(row["subscription_id"]), now_text,
                ),
            )
            if cursor.rowcount != 1:
                continue
            connection.execute(
                """
                INSERT INTO hosting_monitoring_capacity_leases
                    (lease_token, lease_kind, user_id, server_identifier, lease_until, created_at)
                VALUES (?, 'scheduled', ?, ?, ?, ?)
                """,
                (token, user_id, str(row["server_identifier"]), lease_until, now_text),
            )
            item = dict(row)
            item["lease_token"] = token
            item["lease_until"] = lease_until
            item["last_claimed_at"] = now_text
            claimed.append(item)
            active_users.add(user_id)
            if len(claimed) >= slots:
                break
    return claimed


def discord_server_status_lease_is_current(
    *,
    subscription_id: int,
    lease_token: str,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Return whether one exact status-post lease is still enabled and unexpired."""
    if isinstance(subscription_id, bool) or not isinstance(subscription_id, int) or subscription_id < 1:
        raise ValueError("Invalid status subscription.")
    if not isinstance(lease_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", lease_token):
        raise ValueError("Invalid status lease token.")
    current = now or datetime.now(UTC)
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("A timezone-aware lease check time is required.")
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT 1 FROM discord_server_status_subscriptions s
            JOIN hosting_monitoring_capacity_leases c
              ON c.lease_token = s.lease_token AND c.lease_kind = 'scheduled'
            WHERE s.subscription_id = ? AND s.lease_token = ?
              AND s.enabled = 1 AND s.lease_until > ? AND c.lease_until > ?
            """,
            (subscription_id, lease_token, current.astimezone(UTC).isoformat(), current.astimezone(UTC).isoformat()),
        ).fetchone()
    return row is not None


def complete_discord_server_status_check(
    *,
    subscription_id: int,
    lease_token: str,
    state: str,
    success: bool,
    effective_interval_seconds: int,
    latency_ms: int | None = None,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Complete one current lease and persist only normalised status/freshness data."""
    if isinstance(subscription_id, bool) or not isinstance(subscription_id, int) or subscription_id < 1:
        raise ValueError("Invalid status subscription.")
    if not isinstance(lease_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", lease_token):
        raise ValueError("Invalid status lease token.")
    if not isinstance(success, bool):
        raise ValueError("Status check success must be a boolean.")
    if success and state not in {"online", "offline"}:
        raise ValueError("A successful status check must be online or offline.")
    if not success and state != "inconclusive":
        raise ValueError("A failed status check must be marked inconclusive.")
    if (
        isinstance(effective_interval_seconds, bool)
        or not isinstance(effective_interval_seconds, int)
        or not 300 <= effective_interval_seconds <= 3600
    ):
        raise ValueError("Effective status interval must be between 300 and 3600 seconds.")
    if latency_ms is not None and (
        isinstance(latency_ms, bool)
        or not isinstance(latency_ms, int)
        or not 0 <= latency_ms <= 3600000
    ):
        raise ValueError("Status latency is outside the supported range.")
    current = now or datetime.now(UTC)
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("A timezone-aware completion time is required.")
    now_text = current.astimezone(UTC).isoformat()
    next_due = (
        current.astimezone(UTC) + timedelta(seconds=effective_interval_seconds)
    ).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET last_checked_at = ?,
                last_success_at = CASE WHEN ? = 1 THEN ? ELSE last_success_at END,
                last_success_state = CASE WHEN ? = 1 THEN ? ELSE last_success_state END,
                last_state = ?,
                failure_count = CASE WHEN ? = 1 THEN 0 ELSE MIN(failure_count + 1, 1000) END,
                stable_successes = CASE WHEN ? = 1 THEN MIN(stable_successes + 1, 1000) ELSE 0 END,
                effective_interval_seconds = ?,
                next_due_at = ?,
                last_latency_ms = ?,
                lease_token = NULL,
                lease_until = NULL,
                updated_at = ?
            WHERE subscription_id = ? AND lease_token = ? AND enabled = 1
              AND lease_until > ?
              AND EXISTS (
                  SELECT 1 FROM hosting_monitoring_capacity_leases c
                  WHERE c.lease_token = ? AND c.lease_kind = 'scheduled'
                    AND c.lease_until > ?
              )
            """,
            (
                now_text, int(success), now_text, int(success), state, state,
                int(success), int(success), effective_interval_seconds,
                next_due, latency_ms, now_text, subscription_id, lease_token, now_text,
                lease_token, now_text,
            ),
        )
        if cursor.rowcount == 1:
            connection.execute(
                "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
                (lease_token,),
            )
    return cursor.rowcount == 1


def record_performance_sample(
    metrics: dict[str, object],
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Persist one validated, content-free inference measurement for all workers."""
    columns = (
        "timestamp", "model", "prompt_tokens", "reply_tokens", "prompt_eval_ms",
        "generation_ms", "total_model_ms", "wall_time_ms", "tokens_per_second",
        "inference_threads", "cpu_percent", "cpu_count", "effort", "effort_reason",
        "effort_downgraded", "generation_token_budget",
    )
    values = tuple(metrics.get(key) for key in columns)
    with _database(database_path) as connection:
        connection.execute(
            """
            INSERT INTO performance_samples (
                timestamp, model, prompt_tokens, reply_tokens, prompt_eval_ms,
                generation_ms, total_model_ms, wall_time_ms, tokens_per_second,
                inference_threads, cpu_percent, cpu_count, effort, effort_reason,
                effort_downgraded, generation_token_budget
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
        connection.execute(
            """
            DELETE FROM performance_samples
            WHERE id NOT IN (
                SELECT id FROM performance_samples ORDER BY id DESC LIMIT 200
            )
            """
        )


def list_performance_samples(
    *,
    limit: int = 20,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Return the newest bounded inference measurements without chat content."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("Performance history limit must be between 1 and 200.")
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT timestamp, model, prompt_tokens, reply_tokens, prompt_eval_ms,
                   generation_ms, total_model_ms, wall_time_ms, tokens_per_second,
                   inference_threads, cpu_percent, cpu_count, effort, effort_reason,
                   effort_downgraded, generation_token_budget
            FROM performance_samples ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def _validate_username(username: str) -> str:
    """Normalize and validate usernames before they are stored."""
    normalized = username.strip().lower()
    if not _USERNAME_PATTERN.fullmatch(normalized):
        raise AccountError(
            "username must be 3–32 characters using letters, numbers, dots, "
            "underscores or hyphens"
        )
    return normalized


def create_user(
    username: str,
    password: str,
    *,
    role: str = "user",
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> User:
    """Create an account with a password hash; reject invalid roles and duplicate usernames."""
    if role not in {"admin", "user"}:
        raise AccountError("role must be admin or user")
    normalized = _validate_username(username)
    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        raise AccountError(str(exc)) from exc

    created_at = datetime.now(UTC).isoformat()
    try:
        with _database(database_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO users (username, password_hash, role, active, created_at)
                VALUES (?, ?, ?, 1, ?)
                """,
                (normalized, password_hash, role, created_at),
            )
            user_id = int(cursor.lastrowid)
    except sqlite3.IntegrityError as exc:
        raise AccountError("that username is already in use") from exc

    try:
        database_path.chmod(0o600)
    except OSError:
        pass

    return User(
        id=user_id,
        username=normalized,
        role=role,
        active=True,
        created_at=created_at,
        session_version=1,
    )


def create_first_admin(
    username: str,
    password: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> User:
    """Atomically create the first administrator, refusing if any account already exists.

    BEGIN IMMEDIATE serializes competing bootstrap requests so two requests cannot
    both observe an empty users table and create separate initial accounts.
    """
    normalized = _validate_username(username)
    # Ensure a fresh installation has its schema before entering the atomic guard.
    initialise_database(database_path)
    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        raise AccountError(str(exc)) from exc

    created_at = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            """
            SELECT 1 FROM users
            WHERE NOT EXISTS (
                SELECT 1 FROM discord_guest_accounts g WHERE g.user_id = users.id
            )
            LIMIT 1
            """
        ).fetchone()
        if existing is not None:
            raise AccountError("Orinoco setup has already been completed")
        try:
            cursor = connection.execute(
                """
                INSERT INTO users (username, password_hash, role, active, created_at)
                VALUES (?, ?, 'admin', 1, ?)
                """,
                (normalized, password_hash, created_at),
            )
        except sqlite3.IntegrityError as exc:
            raise AccountError("that username is already in use") from exc
        user_id = int(cursor.lastrowid)

    try:
        database_path.chmod(0o600)
    except OSError:
        pass

    return User(
        id=user_id,
        username=normalized,
        role="admin",
        active=True,
        created_at=created_at,
        session_version=1,
    )



def list_users(*, database_path: Path = DEFAULT_DATABASE_PATH) -> list[User]:
    """Return account summaries without exposing password hashes."""
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT id, username, role, active, created_at, session_version
            FROM users
            WHERE NOT EXISTS (
                SELECT 1 FROM discord_guest_accounts g WHERE g.user_id = users.id
            )
            ORDER BY role DESC, username COLLATE NOCASE ASC
            """
        ).fetchall()
    return [
        User(
            id=int(row["id"]),
            username=str(row["username"]),
            role=str(row["role"]),
            active=bool(row["active"]),
            created_at=str(row["created_at"]),
            session_version=int(row["session_version"]),
        )
        for row in rows
    ]


def _invalidate_account_approvals(
    connection: sqlite3.Connection,
    user_id: int,
    reason: str,
) -> int:
    """Atomically invalidate outstanding approvals when account trust changes."""
    now = datetime.now(UTC).isoformat()
    rows = connection.execute(
        "SELECT approval_id FROM approval_requests "
        "WHERE owner_user_id = ? AND status IN ('pending', 'approved')",
        (user_id,),
    ).fetchall()
    invalidated = 0
    for row in rows:
        approval_id = str(row["approval_id"])
        cursor = connection.execute(
            "UPDATE approval_requests SET status = 'invalidated', decided_at = ?, "
            "decided_by_user_id = NULL WHERE approval_id = ? AND owner_user_id = ? "
            "AND status IN ('pending', 'approved')",
            (now, approval_id, user_id),
        )
        if cursor.rowcount:
            connection.execute(
                "INSERT INTO approval_events "
                "(approval_id, actor_user_id, event_type, occurred_at, reason) "
                "VALUES (?, NULL, 'invalidated', ?, ?)",
                (approval_id, now, reason),
            )
            invalidated += 1

    # Enhanced diagnostics consent is tied to the current verified account
    # identity/credential. Any trust or credential change revokes it atomically.
    connection.execute(
        """
        UPDATE hosting_diagnostic_approvals
        SET revoked_at = ?
        WHERE tenant_user_id = ? AND revoked_at IS NULL
        """,
        (now, user_id),
    )
    return invalidated


def set_user_active(
    user_id: int,
    active: bool,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Suspend or reactivate an account while protecting the last active administrator."""
    with _database(database_path) as connection:
        user = connection.execute(
            "SELECT role, active FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if user is None:
            return False
        if not active and str(user["role"]) == "admin" and bool(user["active"]):
            active_admins = connection.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1"
            ).fetchone()[0]
            if int(active_admins) <= 1:
                raise AccountError("the last active administrator cannot be suspended")
        connection.execute(
            "UPDATE users SET active = ?, session_version = session_version + 1 WHERE id = ?",
            (1 if active else 0, user_id),
        )
        _invalidate_account_approvals(connection, user_id, "identity_changed")
        return True


def change_user_password(
    user_id: int,
    current_password: str,
    new_password: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Verify the current password before replacing the stored password hash."""
    try:
        new_hash = hash_password(new_password)
    except ValueError as exc:
        raise AccountError(str(exc)) from exc
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT password_hash, active FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if row is None or not bool(row["active"]):
            return False
        if not verify_password(current_password, str(row["password_hash"])):
            return False
        connection.execute(
            "UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
            (new_hash, user_id),
        )
        _invalidate_account_approvals(connection, user_id, "identity_changed")
        return True


def reset_user_password(
    user_id: int,
    new_password: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Replace a password from an offline operator command and revoke all existing sessions."""
    try:
        new_hash = hash_password(new_password)
    except ValueError as exc:
        raise AccountError(str(exc)) from exc
    with _database(database_path) as connection:
        cursor = connection.execute(
            "UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
            (new_hash, user_id),
        )
        if cursor.rowcount:
            _invalidate_account_approvals(connection, user_id, "identity_changed")
        return cursor.rowcount == 1

def reset_admin_password_with_recovery_token(
    username: str,
    new_password: str,
    recovery_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> User | None:
    """Reset an active administrator once per high-entropy recovery token.

    Only a SHA-256 fingerprint is persisted. The token fingerprint insert and
    password/session update share one IMMEDIATE transaction, so concurrent
    requests cannot consume the same token twice or leave a partial reset.
    """
    normalized = username.strip().lower()
    if not recovery_token or len(recovery_token) < 32:
        return None
    try:
        new_hash = hash_password(new_password)
    except ValueError as exc:
        raise AccountError(str(exc)) from exc

    token_hash = hashlib.sha256(recovery_token.encode("utf-8")).hexdigest()
    consumed_at = datetime.now(UTC).isoformat()
    user_id: int | None = None
    initialise_database(database_path)
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        already_used = connection.execute(
            "SELECT 1 FROM used_admin_recovery_tokens WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if already_used is not None:
            return None

        user = connection.execute(
            """
            SELECT id FROM users
            WHERE username = ? COLLATE NOCASE AND role = 'admin' AND active = 1
            """,
            (normalized,),
        ).fetchone()
        if user is None:
            return None

        user_id = int(user["id"])
        connection.execute(
            """
            UPDATE users
            SET password_hash = ?, session_version = session_version + 1
            WHERE id = ?
            """,
            (new_hash, user_id),
        )
        _invalidate_account_approvals(connection, user_id, "identity_changed")
        connection.execute(
            "INSERT INTO used_admin_recovery_tokens (token_hash, consumed_at) VALUES (?, ?)",
            (token_hash, consumed_at),
        )

    return get_user_by_id(user_id, database_path=database_path)



def get_user_by_username(
    username: str, *, database_path: Path = DEFAULT_DATABASE_PATH
) -> User | None:
    """Look up an account by its case-insensitive username."""
    normalized = username.strip().lower()
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT id, username, role, active, created_at, session_version
            FROM users WHERE username = ? COLLATE NOCASE
            """,
            (normalized,),
        ).fetchone()
    if row is None:
        return None
    return User(
        id=int(row["id"]),
        username=str(row["username"]),
        role=str(row["role"]),
        active=bool(row["active"]),
        created_at=str(row["created_at"]),
        session_version=int(row["session_version"]),
    )




def create_conversation(
    user_id: int,
    *,
    title: str = "New conversation",
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Create a conversation owned by the supplied account and return its ID."""
    now = datetime.now(UTC).isoformat()
    safe_title = " ".join(title.split())[:80] or "New conversation"
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO conversations (user_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, safe_title, now, now),
        )
        return int(cursor.lastrowid)


def list_conversations(
    user_id: int, *, database_path: Path = DEFAULT_DATABASE_PATH
) -> list[dict[str, object]]:
    """List only conversations owned by the supplied account, newest first."""
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT c.id, c.title, c.created_at, c.updated_at,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
            FROM conversations c
            WHERE c.user_id = ?
            ORDER BY c.updated_at DESC, c.id DESC
            """,
            (user_id,),
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "title": str(row["title"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "message_count": int(row["message_count"]),
        }
        for row in rows
    ]


def get_conversation(
    user_id: int,
    conversation_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object] | None:
    """Fetch a conversation and its messages only when the requesting account owns it."""
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT id, title, created_at, updated_at
            FROM conversations WHERE id = ? AND user_id = ?
            """,
            (conversation_id, user_id),
        ).fetchone()
        if row is None:
            return None
        messages = connection.execute(
            """
            SELECT id, role, content, created_at
            FROM messages WHERE conversation_id = ?
            ORDER BY id ASC
            """,
            (conversation_id,),
        ).fetchall()
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "messages": [
            {
                "id": int(message["id"]),
                "role": str(message["role"]),
                "content": str(message["content"]),
                "created_at": str(message["created_at"]),
            }
            for message in messages
        ],
    }




def delete_conversation(
    user_id: int,
    conversation_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Delete one conversation and its messages only when the requesting account owns it."""
    with _database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        )
        return cursor.rowcount > 0


def save_exchange(
    user_id: int,
    conversation_id: int,
    user_content: str,
    assistant_content: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Atomically append a user/assistant exchange after confirming conversation ownership."""
    if not user_content.strip() or len(user_content) > 4000:
        raise ValueError("user message must contain 1–4000 characters")
    if not assistant_content.strip() or len(assistant_content) > 16000:
        raise ValueError("assistant response must contain 1–16000 characters")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        owned = connection.execute(
            "SELECT id FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone()
        if owned is None:
            return False
        connection.executemany(
            """
            INSERT INTO messages (conversation_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            [
                (conversation_id, "user", user_content, now),
                (conversation_id, "assistant", assistant_content, now),
            ],
        )
        connection.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        return True


def get_recent_messages(
    user_id: int,
    conversation_id: int,
    *,
    limit: int = 10,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, str]]:
    """Return a bounded chronological message window for an account-owned conversation."""
    bounded_limit = max(1, min(limit, 20))
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT m.role, m.content
            FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE c.id = ? AND c.user_id = ?
            ORDER BY m.id DESC
            LIMIT ?
            """,
            (conversation_id, user_id, bounded_limit),
        ).fetchall()
    return [
        {"role": str(row["role"]), "content": str(row["content"])}
        for row in reversed(rows)
    ]


def add_conversation_message(
    user_id: int,
    conversation_id: int,
    role: str,
    content: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int | None:
    """Append one validated message to an account-owned conversation."""
    if role not in {"user", "assistant"}:
        raise ValueError("role must be user or assistant")
    if not content.strip() or len(content) > 16000:
        raise ValueError("message must contain 1–16000 characters")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        owned = connection.execute(
            "SELECT id FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone()
        if owned is None:
            return None
        cursor = connection.execute(
            """
            INSERT INTO messages (conversation_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (conversation_id, role, content, now),
        )
        connection.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        return int(cursor.lastrowid)




def get_user_preferences(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Return the account's voice, tone, answer-detail and memory-saving preferences."""
    defaults = {"voice": "bright", "tone": "friendly", "answer_detail": "balanced", "language": "auto", "auto_save_memories": True}
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT voice, tone, answer_detail, language, auto_save_memories FROM user_preferences WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if row is None:
        return defaults
    return {
        "voice": str(row["voice"]),
        "tone": str(row["tone"]),
        "answer_detail": str(row["answer_detail"]),
        "language": str(row["language"]),
        "auto_save_memories": bool(row["auto_save_memories"]),
    }


def update_user_preferences(
    user_id: int,
    *,
    voice: str,
    tone: str,
    answer_detail: str,
    language: str = "auto",
    auto_save_memories: bool = True,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Persist only supported per-user response preferences."""
    allowed = {
        "voice": {"bright", "calm", "professional"},
        "tone": {"friendly", "direct", "playful"},
        "answer_detail": {"concise", "balanced", "detailed"},
        "language": {"auto", "en", "cy"},
    }
    values = {"voice": voice, "tone": tone, "answer_detail": answer_detail, "language": language}
    if not isinstance(auto_save_memories, bool):
        raise ValueError("Automatic memory saving preference must be true or false.")
    for field, choices in allowed.items():
        if values[field] not in choices:
            raise ValueError(f"Unsupported {field.replace('_', ' ')} preference.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute(
            """
            INSERT INTO user_preferences (user_id, voice, tone, answer_detail, language, auto_save_memories, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                voice = excluded.voice,
                tone = excluded.tone,
                answer_detail = excluded.answer_detail,
                language = excluded.language,
                auto_save_memories = excluded.auto_save_memories,
                updated_at = excluded.updated_at
            """,
            (user_id, voice, tone, answer_detail, language, int(auto_save_memories), now),
        )
    return {**values, "auto_save_memories": auto_save_memories}


def get_assistant_persona(
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Return the administrator-managed core persona and humour setting."""
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT core_persona, humour_level FROM assistant_persona WHERE id = 1"
        ).fetchone()
    if row is None:
        return {
            "core_persona": "Be friendly, practical, curious and encouraging. Use British English spelling and UK-friendly examples when relevant.",
            "humour_level": 65,
        }
    return {
        "core_persona": str(row["core_persona"]),
        "humour_level": int(row["humour_level"]),
    }


def update_assistant_persona(
    *,
    core_persona: str,
    humour_level: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Update the global persona after validating its size and humour range."""
    cleaned = " ".join(core_persona.split())
    if not cleaned or len(cleaned) > 2000:
        raise ValueError("Core persona must contain 1–2000 characters.")
    if isinstance(humour_level, bool) or not isinstance(humour_level, int) or not 0 <= humour_level <= 100:
        raise ValueError("Humour level must be a whole number between 0 and 100.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute(
            """
            INSERT INTO assistant_persona (id, core_persona, humour_level, updated_at)
            VALUES (1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                core_persona = excluded.core_persona,
                humour_level = excluded.humour_level,
                updated_at = excluded.updated_at
            """,
            (cleaned, humour_level, now),
        )
    return {"core_persona": cleaned, "humour_level": humour_level}


def create_memory(
    user_id: int,
    content: str,
    *,
    source: str = "manual",
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Save a memory owned by one user."""
    cleaned = " ".join(content.split())
    if not cleaned or len(cleaned) > 1000:
        raise ValueError("memory must contain 1–1000 characters")
    if source not in {"manual", "automatic"}:
        raise ValueError("memory source must be manual or automatic")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        # Keep the count check and insert in one SQL statement so concurrent
        # requests cannot both consume the final memory slot.
        cursor = connection.execute(
            """
            INSERT INTO memories (user_id, content, source, created_at, updated_at)
            SELECT ?, ?, ?, ?, ?
            WHERE (SELECT COUNT(*) FROM memories WHERE user_id = ?) < ?
            """,
            (
                user_id,
                cleaned,
                source,
                now,
                now,
                user_id,
                _max_memories_per_user(),
            ),
        )
        if cursor.rowcount != 1:
            raise MemoryLimitExceeded(
                "This account has reached its personal-memory limit. "
                "Delete an older memory before adding another."
            )
        return int(cursor.lastrowid)


def list_memories(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """List only memories belonging to the requested account."""
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT id, content, source, created_at, updated_at
            FROM memories
            WHERE user_id = ?
            ORDER BY updated_at DESC, id DESC
            """,
            (user_id,),
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "content": str(row["content"]),
            "source": str(row["source"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }
        for row in rows
    ]


def update_memory(
    user_id: int,
    memory_id: int,
    content: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Edit a memory only when its ID and owner account both match."""
    cleaned = " ".join(content.split())
    if not cleaned or len(cleaned) > 1000:
        raise ValueError("memory must contain 1–1000 characters")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            "UPDATE memories SET content = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (cleaned, now, memory_id, user_id),
        )
        return cursor.rowcount == 1


def delete_memory(
    user_id: int,
    memory_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Delete a memory only when its ID and owner account both match."""
    with _database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM memories WHERE id = ? AND user_id = ?",
            (memory_id, user_id),
        )
        return cursor.rowcount == 1




def get_document_usage(
    *,
    owner_user_id: int | None,
    scope: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> tuple[int, int]:
    """Return stored document count and byte usage for one private or shared collection."""
    if scope not in {"private", "shared"}:
        raise ValueError("document scope must be private or shared")
    if (scope == "private") != (owner_user_id is not None):
        raise ValueError("private document usage requires an owner; shared usage does not")
    with _database(database_path) as connection:
        if scope == "private":
            row = connection.execute(
                """
                SELECT COUNT(*) AS document_count, COALESCE(SUM(size_bytes), 0) AS total_bytes
                FROM documents WHERE scope = 'private' AND owner_user_id = ?
                """,
                (owner_user_id,),
            ).fetchone()
        else:
            row = connection.execute(
                """
                SELECT COUNT(*) AS document_count, COALESCE(SUM(size_bytes), 0) AS total_bytes
                FROM documents WHERE scope = 'shared'
                """
            ).fetchone()
    return int(row["document_count"]), int(row["total_bytes"])


def create_document(
    *,
    owner_user_id: int | None,
    scope: str,
    original_name: str,
    stored_path: str,
    file_type: str,
    size_bytes: int,
    sha256: str,
    extracted_text: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Register extracted document content and metadata with private/shared ownership rules."""
    if scope not in {"private", "shared"}:
        raise ValueError("document scope must be private or shared")
    if (scope == "private") != (owner_user_id is not None):
        raise ValueError("private documents require an owner; shared documents do not")
    if not extracted_text.strip() or len(extracted_text) > 200000:
        raise ValueError("extracted document text must contain 1–200000 characters")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO documents (
                owner_user_id, scope, original_name, stored_path, file_type,
                size_bytes, sha256, extracted_text, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                owner_user_id, scope, original_name, stored_path, file_type,
                size_bytes, sha256, extracted_text, now,
            ),
        )
        document_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO documents_fts(rowid, original_name, extracted_text) VALUES (?, ?, ?)",
            (document_id, original_name, extracted_text),
        )
        return document_id


def list_documents(
    user_id: int,
    *,
    shared_only: bool = False,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """List private documents for the user and shared documents available to them."""
    with _database(database_path) as connection:
        if shared_only:
            rows = connection.execute(
                """
                SELECT id, scope, original_name, file_type, size_bytes, created_at
                FROM documents WHERE scope = 'shared'
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT id, scope, original_name, file_type, size_bytes, created_at
                FROM documents
                WHERE scope = 'shared' OR owner_user_id = ?
                ORDER BY created_at DESC, id DESC
                """,
                (user_id,),
            ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "scope": str(row["scope"]),
            "original_name": str(row["original_name"]),
            "file_type": str(row["file_type"]),
            "size_bytes": int(row["size_bytes"]),
            "created_at": str(row["created_at"]),
        }
        for row in rows
    ]


def get_document(
    user_id: int,
    document_id: int,
    *,
    allow_shared: bool = True,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object] | None:
    """Fetch document metadata/content only for its owner or when shared access is allowed."""
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT id, owner_user_id, scope, original_name, stored_path,
                   file_type, size_bytes, sha256, extracted_text, created_at
            FROM documents
            WHERE id = ? AND (owner_user_id = ? OR (scope = 'shared' AND ? = 1))
            """,
            (document_id, user_id, 1 if allow_shared else 0),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "owner_user_id": row["owner_user_id"],
        "scope": str(row["scope"]),
        "original_name": str(row["original_name"]),
        "stored_path": str(row["stored_path"]),
        "file_type": str(row["file_type"]),
        "size_bytes": int(row["size_bytes"]),
        "sha256": str(row["sha256"]),
        "extracted_text": str(row["extracted_text"]),
        "created_at": str(row["created_at"]),
    }


def delete_document(
    user_id: int,
    document_id: int,
    *,
    allow_shared: bool = False,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> str | None:
    """Remove an owned private document or an authorised shared document and return its stored path."""
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT stored_path FROM documents
            WHERE id = ? AND (
                (scope = 'private' AND owner_user_id = ?)
                OR (scope = 'shared' AND ? = 1)
            )
            """,
            (document_id, user_id, 1 if allow_shared else 0),
        ).fetchone()
        if row is None:
            return None
        connection.execute("DELETE FROM documents_fts WHERE rowid = ?", (document_id,))
        connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        return str(row["stored_path"])


def search_documents(
    user_id: int,
    query: str,
    *,
    limit: int = 3,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, str]]:
    """Search private and shared document text while enforcing account-level visibility."""
    import re

    stop_words = {
        "what", "does", "my", "the", "and", "for", "about", "tell", "me", "say",
        "this", "that", "please", "can", "you", "is", "are", "in", "on",
        "of", "to", "a", "an", "it", "i", "we", "our", "your",
    }
    terms = [
        term for term in re.findall(r"[A-Za-z0-9_]{2,}", query.lower())
        if term not in stop_words
    ][:8]
    if not terms:
        return []

    with _database(database_path) as connection:
        def run_search(match_query: str):
            """Run one parameterised FTS query against the caller-visible documents."""
            return connection.execute(
                """
                SELECT d.id, d.original_name,
                       snippet(documents_fts, 1, '', '', ' … ', 18) AS excerpt
                FROM documents_fts
                JOIN documents d ON d.id = documents_fts.rowid
                WHERE documents_fts MATCH ?
                  AND (d.scope = 'shared' OR d.owner_user_id = ?)
                ORDER BY rank
                LIMIT ?
                """,
                (match_query, user_id, max(1, min(limit, 5))),
            ).fetchall()

        rows = run_search(" AND ".join(f'"{term}"' for term in terms))

    return [
        {
            "id": str(row["id"]),
            "name": str(row["original_name"]),
            "excerpt": str(row["excerpt"])[:1600],
        }
        for row in rows
    ]


def get_user_by_id(
    user_id: int, *, database_path: Path = DEFAULT_DATABASE_PATH
) -> User | None:
    """Look up an account by its numeric ID without returning credential material."""
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT id, username, role, active, created_at, session_version
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
    if row is None:
        return None
    return User(
        id=int(row["id"]),
        username=str(row["username"]),
        role=str(row["role"]),
        active=bool(row["active"]),
        created_at=str(row["created_at"]),
        session_version=int(row["session_version"]),
    )


def authenticate_user(
    username: str,
    password: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> User | None:
    """Verify credentials and return only active accounts."""
    normalized = username.strip().lower()
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT id, username, password_hash, role, active, created_at, session_version
            FROM users WHERE username = ? COLLATE NOCASE
            """,
            (normalized,),
        ).fetchone()
    if row is None or not bool(row["active"]):
        return None
    if not verify_password(password, str(row["password_hash"])):
        return None
    return User(
        id=int(row["id"]),
        username=str(row["username"]),
        role=str(row["role"]),
        active=True,
        created_at=str(row["created_at"]),
        session_version=int(row["session_version"]),
    )


class DiscordLinkError(ValueError):
    """Raised when a Discord account link cannot be created or consumed."""


_DISCORD_SNOWFLAKE_PATTERN = re.compile(r"^[1-9][0-9]{0,19}$")
_DISCORD_CODE_HASH_PATTERN = re.compile(r"^[a-f0-9]{64}$")


def _validate_discord_snowflake(value: str) -> str:
    """Validate a Discord snowflake without converting it to a lossy number."""
    normalized = str(value).strip()
    if not _DISCORD_SNOWFLAKE_PATTERN.fullmatch(normalized) or int(normalized) > 18446744073709551615:
        raise DiscordLinkError("Discord IDs must be decimal snowflake strings.")
    return normalized


def create_discord_link_code(
    user_id: int,
    code_hash: str,
    expires_at: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Store only a hashed, short-lived linking code; cap outstanding codes per account."""
    if not _DISCORD_CODE_HASH_PATTERN.fullmatch(code_hash):
        raise DiscordLinkError("Invalid Discord linking code hash.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        account = connection.execute(
            "SELECT active FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if account is None or not bool(account["active"]):
            raise DiscordLinkError("The Orinoco account is unavailable.")
        linked = connection.execute(
            "SELECT 1 FROM discord_account_links WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if linked is not None:
            raise DiscordLinkError("This Orinoco account is already linked to Discord.")
        connection.execute(
            """
            DELETE FROM discord_link_codes
            WHERE user_id = ? AND (consumed_at IS NOT NULL OR expires_at <= ?)
            """,
            (user_id, now),
        )
        outstanding = int(connection.execute(
            """
            SELECT COUNT(*) FROM discord_link_codes
            WHERE user_id = ? AND consumed_at IS NULL AND expires_at > ?
            """,
            (user_id, now),
        ).fetchone()[0])
        if outstanding >= 5:
            raise DiscordLinkError("Too many active linking codes. Wait for one to expire.")
        connection.execute(
            """
            INSERT INTO discord_link_codes
                (code_hash, user_id, created_at, expires_at, consumed_at)
            VALUES (?, ?, ?, ?, NULL)
            """,
            (code_hash, user_id, now, expires_at),
        )


def consume_discord_link_code(
    code_hash: str,
    discord_user_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Atomically consume a valid code and bind one Discord identity to one Orinoco user."""
    if not _DISCORD_CODE_HASH_PATTERN.fullmatch(code_hash):
        raise DiscordLinkError("That Discord linking code is invalid or expired.")
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    now = datetime.now(UTC).isoformat()
    try:
        with _database(database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT user_id, expires_at, consumed_at
                FROM discord_link_codes WHERE code_hash = ?
                """,
                (code_hash,),
            ).fetchone()
            if row is None or row["consumed_at"] is not None or str(row["expires_at"]) <= now:
                raise DiscordLinkError("That Discord linking code is invalid or expired.")
            account = connection.execute(
                "SELECT active FROM users WHERE id = ?",
                (int(row["user_id"]),),
            ).fetchone()
            if account is None or not bool(account["active"]):
                raise DiscordLinkError("The Orinoco account is unavailable.")
            updated = connection.execute(
                """
                UPDATE discord_link_codes SET consumed_at = ?
                WHERE code_hash = ? AND consumed_at IS NULL AND expires_at > ?
                """,
                (now, code_hash, now),
            )
            if updated.rowcount != 1:
                raise DiscordLinkError("That Discord linking code is invalid or expired.")
            connection.execute(
                """
                INSERT INTO discord_account_links (discord_user_id, user_id, linked_at)
                VALUES (?, ?, ?)
                """,
                (discord_user_id, int(row["user_id"]), now),
            )
            return int(row["user_id"])
    except sqlite3.IntegrityError as exc:
        raise DiscordLinkError(
            "That Discord identity or Orinoco account is already linked."
        ) from exc



class DiscordPanelAccountError(ValueError):
    """Raised when a Discord-owned Panel account cannot be linked or selected."""


def _validate_panel_account_id(value: str) -> str:
    """Accept only a bounded numeric Pterodactyl account ID returned by the Panel."""
    normalized = str(value).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,19}", normalized):
        raise DiscordPanelAccountError("The Panel returned an invalid account identity.")
    return normalized


def _sync_discord_panel_credential(
    connection: sqlite3.Connection,
    user_id: int,
    panel_origin: str,
    encrypted_token: str,
    now: str,
) -> None:
    """Atomically make the selected Discord Panel credential active for existing hosting services."""
    connection.execute(
        """
        INSERT INTO hosting_client_credentials (user_id, panel_origin, encrypted_token, linked_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            panel_origin = excluded.panel_origin,
            encrypted_token = excluded.encrypted_token,
            linked_at = excluded.linked_at
        """,
        (user_id, panel_origin, encrypted_token, now),
    )
    _invalidate_account_approvals(connection, user_id, "credential_revoked")
    _release_hosting_monitoring_capacity_leases(connection, user_id)
    connection.execute(
        "UPDATE hosting_monitoring_subscriptions SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ? WHERE user_id = ? AND enabled = 1",
        (now, user_id),
    )


def save_discord_panel_account(
    discord_user_id: str,
    panel_account_id: str,
    panel_username: str,
    panel_origin: str,
    encrypted_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Create or rotate one verified Panel account credential for a Discord identity."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    panel_account_id = _validate_panel_account_id(panel_account_id)
    username = panel_username.strip().lower()
    if not _USERNAME_PATTERN.fullmatch(username):
        raise DiscordPanelAccountError("The Panel returned an invalid account username.")
    if (
        not panel_origin.startswith("https://")
        or len(panel_origin) > 512
        or not encrypted_token
        or len(encrypted_token) > 4096
    ):
        raise DiscordPanelAccountError("Invalid Panel account credential data.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT discord_user_id FROM discord_pterodactyl_accounts WHERE panel_account_id = ?",
            (panel_account_id,),
        ).fetchone()
        if existing is not None and str(existing["discord_user_id"]) != discord_user_id:
            raise DiscordPanelAccountError("That Panel account is already linked to another Discord identity.")
        current = connection.execute(
            "SELECT 1 FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        ).fetchone()
        if current is None:
            has_default = connection.execute(
                "SELECT 1 FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND is_default = 1",
                (discord_user_id,),
            ).fetchone()
            make_default = 0 if has_default else 1
            connection.execute(
                """
                INSERT INTO discord_pterodactyl_accounts
                    (discord_user_id, panel_account_id, panel_username, panel_origin,
                     encrypted_token, is_default, linked_at, last_verified_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (discord_user_id, panel_account_id, username, panel_origin,
                 encrypted_token, make_default, now, now),
            )
        else:
            connection.execute(
                """
                UPDATE discord_pterodactyl_accounts
                SET panel_username = ?, panel_origin = ?, encrypted_token = ?, last_verified_at = ?
                WHERE discord_user_id = ? AND panel_account_id = ?
                """,
                (username, panel_origin, encrypted_token, now, discord_user_id, panel_account_id),
            )
        active = connection.execute(
            "SELECT user_id FROM discord_guest_accounts WHERE discord_user_id = ?",
            (discord_user_id,),
        ).fetchone()
        selected = connection.execute(
            "SELECT is_default FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        ).fetchone()
        if active is not None and selected is not None and bool(selected["is_default"]):
            _sync_discord_panel_credential(
                connection, int(active["user_id"]), panel_origin, encrypted_token, now
            )


def list_discord_panel_accounts(
    discord_user_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, str | bool]]:
    """List safe account metadata for one Discord identity; never return credentials."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT panel_account_id, panel_username, panel_origin, is_default, linked_at, last_verified_at
            FROM discord_pterodactyl_accounts
            WHERE discord_user_id = ?
            ORDER BY is_default DESC, panel_username COLLATE NOCASE ASC
            """,
            (discord_user_id,),
        ).fetchall()
    return [{
        "panel_account_id": str(row["panel_account_id"]),
        "panel_username": str(row["panel_username"]),
        "panel_origin": str(row["panel_origin"]),
        "is_default": bool(row["is_default"]),
        "linked_at": str(row["linked_at"]),
        "last_verified_at": str(row["last_verified_at"]),
    } for row in rows]


def get_discord_panel_account(
    discord_user_id: str,
    panel_account_id: str | None = None,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, str | bool] | None:
    """Return one selected Discord-owned Panel credential record."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    with _database(database_path) as connection:
        if panel_account_id is None:
            row = connection.execute(
                """
                SELECT * FROM discord_pterodactyl_accounts
                WHERE discord_user_id = ?
                ORDER BY is_default DESC, linked_at ASC LIMIT 1
                """,
                (discord_user_id,),
            ).fetchone()
        else:
            panel_account_id = _validate_panel_account_id(panel_account_id)
            row = connection.execute(
                "SELECT * FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
                (discord_user_id, panel_account_id),
            ).fetchone()
    if row is None:
        return None
    return {
        "panel_account_id": str(row["panel_account_id"]),
        "panel_username": str(row["panel_username"]),
        "panel_origin": str(row["panel_origin"]),
        "encrypted_token": str(row["encrypted_token"]),
        "is_default": bool(row["is_default"]),
        "linked_at": str(row["linked_at"]),
        "last_verified_at": str(row["last_verified_at"]),
    }


def get_discord_panel_owner_credentials(
    panel_origin: str,
    panel_account_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, str]]:
    """Return active Discord-linked credentials for one exact verified Panel identity.

    The caller must first obtain panel_account_id from a fresh authenticated
    Client API /account request using the other surface's credential. This
    lookup is only a candidate resolver; callers must revalidate each returned
    credential against the Panel and exact server before sending any message.
    """
    if (
        not isinstance(panel_origin, str)
        or not panel_origin.startswith("https://")
        or len(panel_origin) > 512
        or panel_origin != panel_origin.strip().rstrip("/")
    ):
        raise ValueError("Invalid configured Panel origin.")
    panel_account_id = _validate_panel_account_id(panel_account_id)
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT p.discord_user_id, p.encrypted_token
            FROM discord_pterodactyl_accounts p
            JOIN discord_guest_accounts g
              ON g.discord_user_id = p.discord_user_id
            JOIN users u ON u.id = g.user_id AND u.active = 1
            WHERE p.panel_origin = ? AND p.panel_account_id = ?
            ORDER BY p.last_verified_at DESC, p.discord_user_id ASC
            LIMIT 2
            """,
            (panel_origin, panel_account_id),
        ).fetchall()
    return [
        {
            "discord_user_id": str(row["discord_user_id"]),
            "encrypted_token": str(row["encrypted_token"]),
        }
        for row in rows
    ]


def set_discord_panel_default_account(
    discord_user_id: str,
    panel_account_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Set the default account only when it belongs to the invoking Discord identity."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    panel_account_id = _validate_panel_account_id(panel_account_id)
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        ).fetchone()
        if exists is None:
            return False
        connection.execute(
            "UPDATE discord_pterodactyl_accounts SET is_default = 0 WHERE discord_user_id = ?",
            (discord_user_id,),
        )
        connection.execute(
            "UPDATE discord_pterodactyl_accounts SET is_default = 1 WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        )
    return True



def activate_discord_panel_account(
    discord_user_id: str,
    panel_account_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Atomically select a linked Panel account and rotate the active hosting credential."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    panel_account_id = _validate_panel_account_id(panel_account_id)
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT p.panel_origin, p.encrypted_token, g.user_id
            FROM discord_pterodactyl_accounts p
            JOIN discord_guest_accounts g ON g.discord_user_id = p.discord_user_id
            JOIN users u ON u.id = g.user_id AND u.active = 1
            WHERE p.discord_user_id = ? AND p.panel_account_id = ?
            """,
            (discord_user_id, panel_account_id),
        ).fetchone()
        if row is None:
            return False
        connection.execute(
            "UPDATE discord_pterodactyl_accounts SET is_default = 0 WHERE discord_user_id = ?",
            (discord_user_id,),
        )
        connection.execute(
            "UPDATE discord_pterodactyl_accounts SET is_default = 1 WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        )
        _sync_discord_panel_credential(
            connection, int(row["user_id"]), str(row["panel_origin"]),
            str(row["encrypted_token"]), now,
        )
    return True


def unlink_discord_panel_account(
    discord_user_id: str,
    panel_account_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Atomically unlink one Panel account and rotate or revoke the active credential."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    panel_account_id = _validate_panel_account_id(panel_account_id)
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT is_default FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        ).fetchone()
        if row is None:
            return False
        guest = connection.execute(
            "SELECT user_id FROM discord_guest_accounts WHERE discord_user_id = ?",
            (discord_user_id,),
        ).fetchone()
        # Revoke any guild status posts tied to the Panel account before removing
        # its credential. Release only those subscriptions' scheduled capacity.
        status_tokens = [
            str(item["lease_token"])
            for item in connection.execute(
                """
                SELECT lease_token FROM discord_server_status_subscriptions
                WHERE discord_user_id = ? AND panel_account_id = ? AND enabled = 1
                  AND lease_token IS NOT NULL
                """,
                (discord_user_id, panel_account_id),
            ).fetchall()
        ]
        connection.execute(
            """
            UPDATE discord_server_status_subscriptions
            SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE discord_user_id = ? AND panel_account_id = ? AND enabled = 1
            """,
            (now, discord_user_id, panel_account_id),
        )
        for status_token in status_tokens:
            connection.execute(
                "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
                (status_token,),
            )
        connection.execute(
            "DELETE FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        )
        if bool(row["is_default"]) and guest is not None:
            user_id = int(guest["user_id"])
            replacement = connection.execute(
                """
                SELECT panel_account_id, panel_origin, encrypted_token
                FROM discord_pterodactyl_accounts
                WHERE discord_user_id = ?
                ORDER BY linked_at ASC LIMIT 1
                """,
                (discord_user_id,),
            ).fetchone()
            if replacement is None:
                connection.execute("DELETE FROM hosting_client_credentials WHERE user_id = ?", (user_id,))
                _invalidate_account_approvals(connection, user_id, "credential_revoked")
                _release_hosting_monitoring_capacity_leases(connection, user_id)
                connection.execute(
                    "UPDATE hosting_monitoring_subscriptions SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ? WHERE user_id = ? AND enabled = 1",
                    (now, user_id),
                )
            else:
                connection.execute(
                    "UPDATE discord_pterodactyl_accounts SET is_default = 1 WHERE discord_user_id = ? AND panel_account_id = ?",
                    (discord_user_id, str(replacement["panel_account_id"])),
                )
                _sync_discord_panel_credential(
                    connection, user_id, str(replacement["panel_origin"]),
                    str(replacement["encrypted_token"]), now,
                )
    return True


def delete_discord_panel_account(
    discord_user_id: str,
    panel_account_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revoke one Discord customer's Panel credential and choose a remaining default."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    panel_account_id = _validate_panel_account_id(panel_account_id)
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT is_default FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        ).fetchone()
        if row is None:
            return False
        connection.execute(
            "DELETE FROM discord_pterodactyl_accounts WHERE discord_user_id = ? AND panel_account_id = ?",
            (discord_user_id, panel_account_id),
        )
        if bool(row["is_default"]):
            replacement = connection.execute(
                """
                SELECT panel_account_id FROM discord_pterodactyl_accounts
                WHERE discord_user_id = ? ORDER BY linked_at ASC LIMIT 1
                """,
                (discord_user_id,),
            ).fetchone()
            if replacement is not None:
                connection.execute(
                    "UPDATE discord_pterodactyl_accounts SET is_default = 1 WHERE discord_user_id = ? AND panel_account_id = ?",
                    (discord_user_id, str(replacement["panel_account_id"])),
                )
    return True




def record_discord_panel_link_attempt(
    discord_user_id: str,
    *,
    limit: int = 5,
    window_seconds: int = 600,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Persist a bounded per-Discord-user link-attempt window without storing secrets."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    if not 1 <= limit <= 10 or not 60 <= window_seconds <= 3600:
        raise ValueError("Invalid Discord Panel link rate-limit configuration.")
    now = datetime.now(UTC)
    threshold = (now - timedelta(seconds=window_seconds)).isoformat()
    now_text = now.isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "DELETE FROM discord_panel_link_attempts WHERE attempted_at < ?",
            ((now - timedelta(days=1)).isoformat(),),
        )
        count = connection.execute(
            "SELECT COUNT(*) FROM discord_panel_link_attempts WHERE discord_user_id = ? AND attempted_at >= ?",
            (discord_user_id, threshold),
        ).fetchone()[0]
        if int(count) >= limit:
            return False
        connection.execute(
            "INSERT INTO discord_panel_link_attempts (discord_user_id, attempted_at) VALUES (?, ?)",
            (discord_user_id, now_text),
        )
    return True


def get_discord_panel_customer_user_id(
    discord_user_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int | None:
    """Return the active linked identity, repairing only a missing guest row.

    A Panel account record is the proof of an explicit customer link. If its
    companion guest identity row is missing, recreate an isolated guest and
    restore the selected encrypted credential. Never reactivate a disabled
    identity or create an identity for an unlinked Discord user.
    """
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        linked = connection.execute(
            """
            SELECT panel_account_id, panel_origin, encrypted_token
            FROM discord_pterodactyl_accounts
            WHERE discord_user_id = ?
            ORDER BY is_default DESC, linked_at ASC
            LIMIT 1
            """,
            (discord_user_id,),
        ).fetchone()
        if linked is None:
            return None

        guest = connection.execute(
            """
            SELECT g.user_id, u.active
            FROM discord_guest_accounts g
            JOIN users u ON u.id = g.user_id
            WHERE g.discord_user_id = ?
            """,
            (discord_user_id,),
        ).fetchone()
        if guest is not None:
            # Disabled identities are an explicit revocation; never revive them.
            return int(guest["user_id"]) if bool(guest["active"]) else None

        # The link row survives independently. Rebuild a fresh, non-login
        # identity rather than losing a customer's verified Panel connection.
        username = (
            "discord-guest-"
            + hashlib.sha256(discord_user_id.encode("ascii")).hexdigest()[:18]
            + "-"
            + secrets.token_hex(4)
        )
        password_hash = hash_password(secrets.token_urlsafe(48))
        cursor = connection.execute(
            """
            INSERT INTO users (username, password_hash, role, active, created_at)
            VALUES (?, ?, 'user', 1, ?)
            """,
            (username, password_hash, now),
        )
        user_id = int(cursor.lastrowid)
        connection.execute(
            """
            INSERT INTO discord_guest_accounts (discord_user_id, user_id, created_at)
            VALUES (?, ?, ?)
            """,
            (discord_user_id, user_id, now),
        )
        _sync_discord_panel_credential(
            connection,
            user_id,
            str(linked["panel_origin"]),
            str(linked["encrypted_token"]),
            now,
        )
    try:
        database_path.chmod(0o600)
    except OSError:
        pass
    return user_id


def get_or_create_discord_guest_user_id(
    discord_user_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Return an isolated, non-login guest identity for public Discord chat."""
    discord_user_id = _validate_discord_snowflake(discord_user_id)
    now = datetime.now(UTC).isoformat()
    username = "discord-guest-" + hashlib.sha256(discord_user_id.encode("ascii")).hexdigest()[:18]
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT g.user_id, u.active
            FROM discord_guest_accounts g
            JOIN users u ON u.id = g.user_id
            WHERE g.discord_user_id = ?
            """,
            (discord_user_id,),
        ).fetchone()
        if row is not None and bool(row["active"]):
            return int(row["user_id"])
        if row is not None:
            raise RuntimeError("This Discord guest identity is disabled.")
        # The password is deliberately random and discarded; guest identities
        # are service-owned records, not accounts users can sign into or link.
        password_hash = hash_password(secrets.token_urlsafe(48))
        cursor = connection.execute(
            """
            INSERT INTO users (username, password_hash, role, active, created_at)
            VALUES (?, ?, 'user', 1, ?)
            """,
            (username, password_hash, now),
        )
        user_id = int(cursor.lastrowid)
        connection.execute(
            """
            INSERT INTO discord_guest_accounts (discord_user_id, user_id, created_at)
            VALUES (?, ?, ?)
            """,
            (discord_user_id, user_id, now),
        )
    try:
        database_path.chmod(0o600)
    except OSError:
        pass
    return user_id


def get_discord_guest_conversation_id(
    discord_user_id: str,
    guild_id: str,
    channel_id: str,
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int | None:
    """Return a public-chat conversation scoped to one Discord identity and channel."""
    discord_user_id, guild_id, channel_id = (
        _validate_discord_snowflake(discord_user_id),
        _validate_discord_snowflake(guild_id),
        _validate_discord_snowflake(channel_id),
    )
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT dc.conversation_id
            FROM discord_guest_conversations dc
            JOIN discord_guest_accounts g ON g.discord_user_id = dc.discord_user_id
            JOIN users u ON u.id = g.user_id
            JOIN conversations c ON c.id = dc.conversation_id
            WHERE dc.discord_user_id = ? AND dc.guild_id = ? AND dc.channel_id = ?
              AND g.user_id = ? AND u.active = 1 AND c.user_id = ?
            """,
            (discord_user_id, guild_id, channel_id, user_id, user_id),
        ).fetchone()
    return int(row["conversation_id"]) if row is not None else None


def set_discord_guest_conversation_id(
    discord_user_id: str,
    guild_id: str,
    channel_id: str,
    conversation_id: int,
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Persist public-chat continuity without crossing Discord guest identities."""
    discord_user_id, guild_id, channel_id = (
        _validate_discord_snowflake(discord_user_id),
        _validate_discord_snowflake(guild_id),
        _validate_discord_snowflake(channel_id),
    )
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        guest = connection.execute(
            """
            SELECT g.user_id, u.active FROM discord_guest_accounts g
            JOIN users u ON u.id = g.user_id WHERE g.discord_user_id = ?
            """,
            (discord_user_id,),
        ).fetchone()
        conversation = connection.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if (
            guest is None or int(guest["user_id"]) != user_id or not bool(guest["active"])
            or conversation is None or int(conversation["user_id"]) != user_id
        ):
            return False
        connection.execute(
            """
            INSERT INTO discord_guest_conversations
                (discord_user_id, guild_id, channel_id, conversation_id, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(discord_user_id, guild_id, channel_id) DO UPDATE SET
                conversation_id = excluded.conversation_id,
                updated_at = excluded.updated_at
            """,
            (discord_user_id, guild_id, channel_id, conversation_id, now),
        )
    return True


def get_discord_linked_user_id(
    discord_user_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int | None:
    """Resolve a linked Discord identity only to an active Orinoco account."""
    try:
        discord_user_id = _validate_discord_snowflake(discord_user_id)
    except DiscordLinkError:
        return None
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT u.id, u.active
            FROM discord_account_links l
            JOIN users u ON u.id = l.user_id
            WHERE l.discord_user_id = ?
            """,
            (discord_user_id,),
        ).fetchone()
    if row is None or not bool(row["active"]):
        return None
    return int(row["id"])


def is_discord_account_linked(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Return whether an Orinoco account currently owns a Discord identity link."""
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT 1 FROM discord_account_links WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return row is not None


def unlink_discord_account(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revoke a user's Discord link immediately without deleting Orinoco data."""
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM discord_account_links WHERE user_id = ?",
            (user_id,),
        )
        connection.execute(
            "DELETE FROM discord_link_codes WHERE user_id = ?",
            (user_id,),
        )
        # Unlinking revokes the identity that may confirm a pending server
        # action. Invalidate approvals atomically so relinking cannot revive them.
        pending = connection.execute(
            "SELECT approval_id FROM approval_requests "
            "WHERE owner_user_id = ? AND status IN ('pending', 'approved') "
            "AND json_extract(intent_json, '$.operation') LIKE 'pterodactyl.server.%'",
            (user_id,),
        ).fetchall()
        connection.execute(
            """
            UPDATE approval_requests
            SET status = 'invalidated', decided_at = ?, decided_by_user_id = NULL
            WHERE owner_user_id = ? AND status IN ('pending', 'approved')
              AND json_extract(intent_json, '$.operation') LIKE 'pterodactyl.server.%'
            """,
            (now, user_id),
        )
        connection.executemany(
            """
            INSERT INTO approval_events
                (approval_id, actor_user_id, event_type, occurred_at, reason)
            VALUES (?, NULL, 'invalidated', ?, 'identity_changed')
            """,
            [(str(row["approval_id"]), now) for row in pending],
        )
    return cursor.rowcount > 0


def _validate_discord_channel_ids(guild_id: str, channel_id: str) -> tuple[str, str]:
    return (
        _validate_discord_snowflake(guild_id),
        _validate_discord_snowflake(channel_id),
    )


def get_discord_channel_policy(
    guild_id: str,
    channel_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object] | None:
    """Return a configured channel policy; None means default-deny."""
    guild_id, channel_id = _validate_discord_channel_ids(guild_id, channel_id)
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT guild_id, channel_id, enabled, mode, updated_at
            FROM discord_channel_policies
            WHERE guild_id = ? AND channel_id = ?
            """,
            (guild_id, channel_id),
        ).fetchone()
    if row is None:
        return None
    return {
        "guild_id": str(row["guild_id"]),
        "channel_id": str(row["channel_id"]),
        "enabled": bool(row["enabled"]),
        "mode": str(row["mode"]),
        "updated_at": str(row["updated_at"]),
    }


def list_discord_channel_policies(
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """List administrator-configured channel policies without exposing secrets."""
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT guild_id, channel_id, enabled, mode, updated_at
            FROM discord_channel_policies
            ORDER BY guild_id, channel_id
            """
        ).fetchall()
    return [
        {
            "guild_id": str(row["guild_id"]),
            "channel_id": str(row["channel_id"]),
            "enabled": bool(row["enabled"]),
            "mode": str(row["mode"]),
            "updated_at": str(row["updated_at"]),
        }
        for row in rows
    ]


def set_discord_channel_policy(
    guild_id: str,
    channel_id: str,
    *,
    enabled: bool,
    mode: str,
    updated_by_user_id: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Upsert an administrator-controlled allowlist and response mode."""
    guild_id, channel_id = _validate_discord_channel_ids(guild_id, channel_id)
    if mode not in {"mention_only", "natural"}:
        raise DiscordLinkError("Discord channel mode must be mention_only or natural.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute(
            """
            INSERT INTO discord_channel_policies
                (guild_id, channel_id, enabled, mode, updated_by_user_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, channel_id) DO UPDATE SET
                enabled = excluded.enabled,
                mode = excluded.mode,
                updated_by_user_id = excluded.updated_by_user_id,
                updated_at = excluded.updated_at
            """,
            (guild_id, channel_id, 1 if enabled else 0, mode, updated_by_user_id, now),
        )
    return {
        "guild_id": guild_id,
        "channel_id": channel_id,
        "enabled": bool(enabled),
        "mode": mode,
        "updated_at": now,
    }


def delete_discord_channel_policy(
    guild_id: str,
    channel_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Remove a channel allowlist entry, returning it to default-deny."""
    guild_id, channel_id = _validate_discord_channel_ids(guild_id, channel_id)
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            DELETE FROM discord_channel_policies
            WHERE guild_id = ? AND channel_id = ?
            """,
            (guild_id, channel_id),
        )
    return cursor.rowcount > 0


def get_discord_conversation_id(
    discord_user_id: str,
    guild_id: str,
    channel_id: str,
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int | None:
    """Return a Discord channel's conversation only for its linked active account."""
    discord_user_id, guild_id, channel_id = (
        _validate_discord_snowflake(discord_user_id),
        _validate_discord_snowflake(guild_id),
        _validate_discord_snowflake(channel_id),
    )
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT dc.conversation_id
            FROM discord_conversations dc
            JOIN discord_account_links l
                ON l.discord_user_id = dc.discord_user_id
            JOIN users u ON u.id = l.user_id
            JOIN conversations c ON c.id = dc.conversation_id
            WHERE dc.discord_user_id = ?
              AND dc.guild_id = ?
              AND dc.channel_id = ?
              AND l.user_id = ?
              AND u.active = 1
              AND c.user_id = ?
            """,
            (discord_user_id, guild_id, channel_id, user_id, user_id),
        ).fetchone()
    return int(row["conversation_id"]) if row is not None else None


def set_discord_conversation_id(
    discord_user_id: str,
    guild_id: str,
    channel_id: str,
    conversation_id: int,
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Persist per-linked-user/channel continuity without permitting cross-account mapping."""
    discord_user_id, guild_id, channel_id = (
        _validate_discord_snowflake(discord_user_id),
        _validate_discord_snowflake(guild_id),
        _validate_discord_snowflake(channel_id),
    )
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        link = connection.execute(
            """
            SELECT l.user_id, u.active
            FROM discord_account_links l
            JOIN users u ON u.id = l.user_id
            WHERE l.discord_user_id = ?
            """,
            (discord_user_id,),
        ).fetchone()
        conversation = connection.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if (
            link is None
            or int(link["user_id"]) != user_id
            or not bool(link["active"])
            or conversation is None
            or int(conversation["user_id"]) != user_id
        ):
            return False
        connection.execute(
            """
            INSERT INTO discord_conversations
                (discord_user_id, guild_id, channel_id, conversation_id, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(discord_user_id, guild_id, channel_id) DO UPDATE SET
                conversation_id = excluded.conversation_id,
                updated_at = excluded.updated_at
            """,
            (discord_user_id, guild_id, channel_id, conversation_id, now),
        )
    return True


class HostingCredentialError(ValueError):
    """Raised when a customer hosting credential cannot be stored or retrieved."""


def save_hosting_client_credential(
    user_id: int,
    panel_origin: str,
    encrypted_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Store an already-encrypted Client API token for one active Orinoco account."""
    if not panel_origin or len(panel_origin) > 512 or not encrypted_token or len(encrypted_token) > 4096:
        raise HostingCredentialError("Invalid hosting credential data.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        account = connection.execute(
            "SELECT active FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if account is None or not bool(account["active"]):
            raise HostingCredentialError("The Orinoco account is unavailable.")
        connection.execute(
            """
            INSERT INTO hosting_client_credentials
                (user_id, panel_origin, encrypted_token, linked_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                panel_origin = excluded.panel_origin,
                encrypted_token = excluded.encrypted_token,
                linked_at = excluded.linked_at
            """,
            (user_id, panel_origin, encrypted_token, now),
        )
        _invalidate_account_approvals(connection, user_id, "credential_revoked")
        _release_hosting_monitoring_capacity_leases(connection, user_id)
        connection.execute(
            "UPDATE hosting_monitoring_subscriptions SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ? WHERE user_id = ? AND enabled = 1",
            (now, user_id),
        )


def get_hosting_client_credential(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, str] | None:
    """Return only the calling account's encrypted credential record."""
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT h.panel_origin, h.encrypted_token, h.linked_at
            FROM hosting_client_credentials h
            JOIN users u ON u.id = h.user_id
            WHERE h.user_id = ? AND u.active = 1
            """,
            (user_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "panel_origin": str(row["panel_origin"]),
        "encrypted_token": str(row["encrypted_token"]),
        "linked_at": str(row["linked_at"]),
    }


def delete_hosting_client_credential(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revoke Orinoco's use of one customer's stored Panel credential."""
    with _database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM hosting_client_credentials WHERE user_id = ?",
            (user_id,),
        )
        if cursor.rowcount:
            _invalidate_account_approvals(connection, user_id, "credential_revoked")
            _release_hosting_monitoring_capacity_leases(connection, user_id)
            connection.execute(
                "UPDATE hosting_monitoring_subscriptions SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ? WHERE user_id = ? AND enabled = 1",
                (datetime.now(UTC).isoformat(), user_id),
            )
    return cursor.rowcount == 1


def enable_hosting_monitoring_subscription(
    user_id: int,
    server_identifier: str,
    server_name: str,
    *,
    interval_seconds: int = 600,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Persist explicit customer opt-in for one server owned by their linked account."""
    if not isinstance(server_identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
        raise ValueError("Invalid server identifier.")
    if not isinstance(server_name, str):
        server_name = ""
    server_name = re.sub(r"[\x00-\x1f\x7f]+", " ", server_name).strip()[:100]
    if isinstance(interval_seconds, bool) or interval_seconds not in {600, 900, 1200, 1800}:
        raise ValueError("Monitoring interval must be 10, 15, 20 or 30 minutes.")
    now = datetime.now(UTC)
    now_text = now.isoformat()
    stagger = int.from_bytes(
        hashlib.sha256(f"{user_id}:{server_identifier}".encode("utf-8")).digest()[:4],
        "big",
    ) % interval_seconds
    next_due = (now + timedelta(seconds=interval_seconds + stagger)).isoformat()
    with _database(database_path) as connection:
        account = connection.execute(
            """
            SELECT u.active, h.user_id
            FROM users u JOIN hosting_client_credentials h ON h.user_id = u.id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
        if account is None or not bool(account["active"]):
            raise HostingCredentialError("Connect an active Pterodactyl account first.")
        connection.execute(
            """
            INSERT INTO hosting_monitoring_subscriptions
                (user_id, server_identifier, server_name, enabled, interval_seconds,
                 next_due_at, last_checked_at, last_success_at, last_state,
                 failure_count, stable_successes, incident_active, notifications_enabled,
                 incident_id, created_at, updated_at)
            VALUES (?, ?, ?, 1, ?, ?, NULL, NULL, 'unknown', 0, 0, 0, 0, NULL, ?, ?)
            ON CONFLICT(user_id, server_identifier) DO UPDATE SET
                server_name = excluded.server_name,
                enabled = 1,
                interval_seconds = excluded.interval_seconds,
                next_due_at = excluded.next_due_at,
                last_checked_at = NULL,
                last_success_at = NULL,
                last_state = 'unknown',
                failure_count = 0,
                stable_successes = 0,
                incident_active = 0,
                notifications_enabled = 0,
                incident_id = NULL,
                lease_token = NULL,
                lease_until = NULL,
                updated_at = excluded.updated_at
            """,
            (user_id, server_identifier, server_name, interval_seconds, next_due, now_text, now_text),
        )
        row = connection.execute(
            """
            SELECT server_identifier, server_name, enabled, interval_seconds,
                   effective_interval_seconds, next_due_at, last_checked_at, last_success_at,
                   last_state, failure_count, stable_successes, incident_active,
                   notifications_enabled, last_latency_ms, scheduler_lag_seconds
            FROM hosting_monitoring_subscriptions
            WHERE user_id = ? AND server_identifier = ?
            """,
            (user_id, server_identifier),
        ).fetchone()
    return dict(row)


def list_hosting_monitoring_subscriptions(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Return only the calling customer's monitoring consent and safe status fields."""
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT server_identifier, server_name, enabled, interval_seconds,
                   next_due_at, last_checked_at, last_success_at, last_state,
                   failure_count, stable_successes, incident_active
            FROM hosting_monitoring_subscriptions
            WHERE user_id = ?
            ORDER BY server_name COLLATE NOCASE, server_identifier
            """,
            (user_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def disable_hosting_monitoring_subscription(
    user_id: int,
    server_identifier: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Immediately revoke one customer's consent and release only its own scheduled lease."""
    if not isinstance(server_identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
        raise ValueError("Invalid server identifier.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT lease_token FROM hosting_monitoring_subscriptions
            WHERE user_id = ? AND server_identifier = ? AND enabled = 1
            """,
            (user_id, server_identifier),
        ).fetchone()
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET enabled = 0, notifications_enabled = 0, incident_id = NULL,
                lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE user_id = ? AND server_identifier = ? AND enabled = 1
            """,
            (now, user_id, server_identifier),
        )
        if cursor.rowcount == 1 and row is not None and row["lease_token"]:
            connection.execute(
                "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
                (str(row["lease_token"]),),
            )
    return cursor.rowcount == 1


def acquire_hosting_monitoring_capacity_lease(
    user_id: int,
    server_identifier: str,
    *,
    max_concurrency: int = 2,
    lease_seconds: int = 60,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> str | None:
    """Reserve shared Panel capacity for an authenticated, on-demand resource refresh."""
    if not isinstance(server_identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
        raise ValueError("Invalid server identifier.")
    if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or not 1 <= max_concurrency <= 8:
        raise ValueError("Monitoring concurrency must be between 1 and 8.")
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 10 <= lease_seconds <= 300:
        raise ValueError("On-demand capacity lease must be between 10 and 300 seconds.")
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Capacity lease time must include a timezone.")
    now_text = current.astimezone(UTC).isoformat()
    lease_until = (current.astimezone(UTC) + timedelta(seconds=lease_seconds)).isoformat()
    token = secrets.token_urlsafe(32)
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        account = connection.execute(
            """
            SELECT 1 FROM users u
            JOIN hosting_client_credentials h ON h.user_id = u.id
            WHERE u.id = ? AND u.active = 1
            """,
            (user_id,),
        ).fetchone()
        if account is None:
            return None
        provider = connection.execute(
            "SELECT retry_after_until FROM hosting_monitoring_provider_state WHERE id = 1"
        ).fetchone()
        if provider is not None and provider["retry_after_until"]:
            try:
                retry_until = datetime.fromisoformat(str(provider["retry_after_until"]))
            except ValueError:
                retry_until = None
            if retry_until is not None and retry_until.tzinfo is not None and retry_until > current.astimezone(UTC):
                return None
        connection.execute(
            "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_until <= ?",
            (now_text,),
        )
        active = connection.execute(
            "SELECT COUNT(*) FROM hosting_monitoring_capacity_leases WHERE lease_until > ?",
            (now_text,),
        ).fetchone()[0]
        if int(active) >= max_concurrency:
            return None
        connection.execute(
            """
            INSERT INTO hosting_monitoring_capacity_leases
                (lease_token, lease_kind, user_id, server_identifier, lease_until, created_at)
            VALUES (?, 'on_demand', ?, ?, ?, ?)
            """,
            (token, user_id, server_identifier, lease_until, now_text),
        )
    return token


def release_hosting_monitoring_capacity_lease(
    lease_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Release one scheduled or on-demand shared capacity reservation."""
    if not isinstance(lease_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", lease_token):
        raise ValueError("Invalid capacity lease token.")
    with _database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ?",
            (lease_token,),
        )
    return cursor.rowcount == 1


def claim_due_hosting_monitoring_subscription(
    *,
    now: datetime | None = None,
    lease_seconds: int = 120,
    max_concurrency: int = 2,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object] | None:
    """Atomically lease one due server, prioritising customers least recently served."""
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Scheduler time must include a timezone.")
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 30 <= lease_seconds <= 900:
        raise ValueError("Monitoring lease must be between 30 and 900 seconds.")
    if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or not 1 <= max_concurrency <= 8:
        raise ValueError("Monitoring concurrency must be between 1 and 8.")
    now_text = current.astimezone(UTC).isoformat()
    lease_until = (current.astimezone(UTC) + timedelta(seconds=lease_seconds)).isoformat()
    lease_token = secrets.token_urlsafe(32)
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        provider = connection.execute(
            "SELECT retry_after_until, consecutive_incident_claims FROM hosting_monitoring_provider_state WHERE id = 1"
        ).fetchone()
        if provider is not None and provider["retry_after_until"]:
            try:
                retry_until = datetime.fromisoformat(str(provider["retry_after_until"]))
            except ValueError:
                retry_until = None
            if retry_until is not None and retry_until.tzinfo is not None and retry_until > current.astimezone(UTC):
                return None
        connection.execute(
            "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_until <= ?",
            (now_text,),
        )
        active_capacity = connection.execute(
            "SELECT COUNT(*) FROM hosting_monitoring_capacity_leases WHERE lease_until > ?",
            (now_text,),
        ).fetchone()[0]
        if int(active_capacity) >= max_concurrency:
            return None
        row = connection.execute(
            """
            SELECT s.subscription_id, s.user_id, s.server_identifier, s.server_name,
                   s.interval_seconds, s.effective_interval_seconds, s.next_due_at,
                   s.last_state, s.failure_count, s.stable_successes, s.incident_active
            FROM hosting_monitoring_subscriptions s
            JOIN users u ON u.id = s.user_id AND u.active = 1
            JOIN hosting_client_credentials h ON h.user_id = s.user_id
            LEFT JOIN hosting_monitoring_customer_fairness f ON f.user_id = s.user_id
            WHERE s.enabled = 1
              AND s.next_due_at <= ?
              AND (s.lease_until IS NULL OR s.lease_until <= ?)
            ORDER BY
                CASE
                    WHEN COALESCE((SELECT consecutive_incident_claims FROM hosting_monitoring_provider_state WHERE id = 1), 0) >= 2
                         AND EXISTS (
                            SELECT 1 FROM hosting_monitoring_subscriptions routine
                            WHERE routine.enabled = 1 AND routine.incident_active = 0
                              AND routine.next_due_at <= ?
                         )
                    THEN s.incident_active
                    ELSE CASE WHEN s.incident_active = 1 THEN 0 ELSE 1 END
                END,
                COALESCE(f.last_claimed_at, '') ASC,
                s.next_due_at ASC,
                s.user_id ASC,
                s.subscription_id ASC
            LIMIT 1
            """,
            (now_text, now_text, now_text),
        ).fetchone()
        if row is None:
            return None
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET lease_token = ?, lease_until = ?, last_claimed_at = ?, updated_at = ?
            WHERE subscription_id = ? AND enabled = 1
              AND (lease_until IS NULL OR lease_until <= ?)
            """,
            (lease_token, lease_until, now_text, now_text, row["subscription_id"], now_text),
        )
        if cursor.rowcount != 1:
            return None
        connection.execute(
            """
            INSERT INTO hosting_monitoring_customer_fairness (user_id, last_claimed_at, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                last_claimed_at = excluded.last_claimed_at,
                updated_at = excluded.updated_at
            """,
            (row["user_id"], now_text, now_text),
        )
        connection.execute(
            """
            UPDATE hosting_monitoring_provider_state
            SET consecutive_incident_claims = CASE WHEN ? = 1
                THEN MIN(1000, consecutive_incident_claims + 1) ELSE 0 END,
                updated_at = ?
            WHERE id = 1
            """,
            (1 if bool(row["incident_active"]) else 0, now_text),
        )
        connection.execute(
            """
            INSERT INTO hosting_monitoring_capacity_leases
                (lease_token, lease_kind, user_id, server_identifier, lease_until, created_at)
            VALUES (?, 'scheduled', ?, ?, ?, ?)
            """,
            (lease_token, row["user_id"], row["server_identifier"], lease_until, now_text),
        )
        result = dict(row)
        result.update({"lease_token": lease_token, "lease_until": lease_until})
    return result


def release_hosting_monitoring_lease(
    user_id: int,
    server_identifier: str,
    lease_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Release a live lease without changing the due time when the module is paused."""
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE user_id = ? AND server_identifier = ? AND lease_token = ?
            """,
            (now, user_id, server_identifier, lease_token),
        )
        connection.execute(
            "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
            (lease_token,),
        )
    return cursor.rowcount == 1


def hosting_monitoring_lease_is_current(
    user_id: int,
    server_identifier: str,
    lease_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revalidate active consent, account and linked Panel credential before each provider call."""
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT 1
            FROM hosting_monitoring_subscriptions s
            JOIN users u ON u.id = s.user_id AND u.active = 1
            JOIN hosting_client_credentials h ON h.user_id = s.user_id
            WHERE s.user_id = ? AND s.server_identifier = ?
              AND s.enabled = 1 AND s.lease_token = ?
            """,
            (user_id, server_identifier, lease_token),
        ).fetchone()
    return row is not None


def complete_hosting_monitoring_check(
    user_id: int,
    server_identifier: str,
    lease_token: str,
    *,
    observed_state: str | None,
    success: bool,
    next_due_at: datetime,
    latency_ms: int | None = None,
    scheduler_lag_seconds: int = 0,
    effective_interval_seconds: int | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Complete only the current lease while consent, account and Panel credential remain valid."""
    if not isinstance(server_identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
        raise ValueError("Invalid server identifier.")
    if not isinstance(lease_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", lease_token):
        raise ValueError("Invalid monitoring lease token.")
    if observed_state not in {None, "unknown", "running", "starting", "stopping", "offline"}:
        raise ValueError("Invalid monitoring observation.")
    if not isinstance(success, bool):
        raise ValueError("Monitoring result must be boolean.")
    if next_due_at.tzinfo is None or next_due_at.utcoffset() is None:
        raise ValueError("Next monitoring time must include a timezone.")
    if latency_ms is not None and (isinstance(latency_ms, bool) or not isinstance(latency_ms, int) or not 0 <= latency_ms <= 3600000):
        raise ValueError("Monitoring latency is outside the supported range.")
    if isinstance(scheduler_lag_seconds, bool) or not isinstance(scheduler_lag_seconds, int) or not 0 <= scheduler_lag_seconds <= 604800:
        raise ValueError("Monitoring scheduler lag is outside the supported range.")
    if effective_interval_seconds is not None and (
        isinstance(effective_interval_seconds, bool)
        or not isinstance(effective_interval_seconds, int)
        or not 600 <= effective_interval_seconds <= 3600
    ):
        raise ValueError("Effective monitoring interval is outside the supported range.")
    now_text = datetime.now(UTC).isoformat()
    next_text = next_due_at.astimezone(UTC).isoformat()
    with _database(database_path) as connection:
        account = connection.execute(
            """
            SELECT u.active, h.user_id
            FROM users u
            JOIN hosting_client_credentials h ON h.user_id = u.id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
        if account is None or not bool(account["active"]):
            connection.execute(
                """
                UPDATE hosting_monitoring_subscriptions
                SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
                WHERE user_id = ? AND server_identifier = ? AND lease_token = ?
                """,
                (now_text, user_id, server_identifier, lease_token),
            )
            connection.execute(
                "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ?",
                (lease_token,),
            )
            return False
        row = connection.execute(
            """
            SELECT failure_count, stable_successes, incident_active, incident_id,
                   notifications_enabled, server_name
            FROM hosting_monitoring_subscriptions
            WHERE user_id = ? AND server_identifier = ? AND enabled = 1 AND lease_token = ?
            """,
            (user_id, server_identifier, lease_token),
        ).fetchone()
        if row is None:
            return False
        failures = int(row["failure_count"])
        stable = int(row["stable_successes"])
        was_incident = bool(row["incident_active"])
        incident = was_incident
        incident_id = str(row["incident_id"]) if row["incident_id"] else None
        notification_event: tuple[str, str, str, str] | None = None
        if success:
            state = observed_state or "unknown"
            if state == "running":
                failures = 0
                stable = min(1000, stable + 1)
                if incident and stable >= 3:
                    incident = False
            elif state in {"offline", "starting", "stopping"}:
                failures = min(1000, failures + 1)
                stable = 0
                if failures >= 2:
                    incident = True
            else:
                stable = 0
        else:
            failures = min(1000, failures + 1)
            stable = 0
        if not was_incident and incident:
            incident_id = now_text
            event_key = f"{server_identifier}:incident:{incident_id}"
            notification_event = (
                "incident_started",
                event_key,
                "Hosting incident detected",
                f"{str(row['server_name'])[:100]} is not reporting a healthy running state. Orinoco will keep checking it.",
            )
        elif was_incident and not incident:
            recovered_id = incident_id or now_text
            event_key = f"{server_identifier}:recovered:{recovered_id}"
            notification_event = (
                "incident_recovered",
                event_key,
                "Hosting server recovered",
                f"{str(row['server_name'])[:100]} is reporting as running again.",
            )
            incident_id = None
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET next_due_at = ?, last_checked_at = ?,
                last_success_at = CASE WHEN ? = 1 THEN ? ELSE last_success_at END,
                last_state = CASE WHEN ? = 1 THEN ? ELSE last_state END,
                failure_count = ?, stable_successes = ?, incident_active = ?, incident_id = ?,
                last_latency_ms = ?, scheduler_lag_seconds = ?,
                effective_interval_seconds = COALESCE(?, effective_interval_seconds),
                lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE user_id = ? AND server_identifier = ? AND enabled = 1 AND lease_token = ?
            """,
            (
                next_text, now_text, 1 if success else 0, now_text,
                1 if success else 0, observed_state or "unknown",
                failures, stable, 1 if incident else 0, incident_id, latency_ms,
                scheduler_lag_seconds, effective_interval_seconds, now_text,
                user_id, server_identifier, lease_token,
            ),
        )
        if cursor.rowcount == 1:
            connection.execute(
                "DELETE FROM hosting_monitoring_capacity_leases WHERE lease_token = ? AND lease_kind = 'scheduled'",
                (lease_token,),
            )
            if notification_event is not None and bool(row["notifications_enabled"]):
                event_type, event_key, title, body = notification_event
                connection.execute(
                    """
                    INSERT OR IGNORE INTO hosting_monitoring_notifications
                        (user_id, server_identifier, event_key, event_type, title, body, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, server_identifier, event_key, event_type, title, body, now_text),
                )
    return cursor.rowcount == 1


def update_hosting_monitoring_provider_state(
    *,
    retry_after_until: datetime | None = None,
    latency_ms: int | None = None,
    failed: bool = False,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Persist Panel-wide throttling and latency signals shared by all customer jobs."""
    if retry_after_until is not None and (
        retry_after_until.tzinfo is None or retry_after_until.utcoffset() is None
    ):
        raise ValueError("Provider retry time must include a timezone.")
    if latency_ms is not None and (
        isinstance(latency_ms, bool) or not isinstance(latency_ms, int) or not 0 <= latency_ms <= 3600000
    ):
        raise ValueError("Provider latency is outside the supported range.")
    now = datetime.now(UTC).isoformat()
    retry_text = retry_after_until.astimezone(UTC).isoformat() if retry_after_until else None
    with _database(database_path) as connection:
        connection.execute(
            """
            UPDATE hosting_monitoring_provider_state
            SET retry_after_until = COALESCE(?, retry_after_until),
                consecutive_failures = CASE WHEN ? = 1
                    THEN MIN(1000, consecutive_failures + 1) ELSE 0 END,
                last_latency_ms = COALESCE(?, last_latency_ms),
                last_error_at = CASE WHEN ? = 1 THEN ? ELSE last_error_at END,
                updated_at = ?
            WHERE id = 1
            """,
            (retry_text, 1 if failed else 0, latency_ms, 1 if failed else 0, now, now),
        )


def set_hosting_monitoring_notifications(
    user_id: int,
    server_identifier: str,
    enabled: bool,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Enable or disable private inbox alerts for one active monitoring subscription."""
    if not isinstance(server_identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
        raise ValueError("Invalid server identifier.")
    if not isinstance(enabled, bool):
        raise ValueError("Notification preference must be boolean.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT server_name, incident_active, incident_id
            FROM hosting_monitoring_subscriptions
            WHERE user_id = ? AND server_identifier = ? AND enabled = 1
            """,
            (user_id, server_identifier),
        ).fetchone()
        if row is None:
            return False
        connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET notifications_enabled = ?, updated_at = ?
            WHERE user_id = ? AND server_identifier = ? AND enabled = 1
            """,
            (1 if enabled else 0, now, user_id, server_identifier),
        )
        if not enabled:
            connection.execute(
                """
                UPDATE hosting_monitoring_notifications
                SET discord_delivered_at = COALESCE(discord_delivered_at, ?),
                    discord_delivery_token = NULL,
                    discord_delivery_discord_user_id = NULL,
                    discord_delivery_lease_until = NULL
                WHERE user_id = ? AND server_identifier = ?
                  AND discord_delivered_at IS NULL
                """,
                (now, user_id, server_identifier),
            )
        if enabled and bool(row["incident_active"]) and row["incident_id"]:
            incident_id = str(row["incident_id"])
            event_key = f"{server_identifier}:incident:{incident_id}"
            connection.execute(
                """
                INSERT OR IGNORE INTO hosting_monitoring_notifications
                    (user_id, server_identifier, event_key, event_type, title, body, created_at)
                VALUES (?, ?, ?, 'incident_active', ?, ?, ?)
                """,
                (
                    user_id, server_identifier, event_key,
                    "Hosting incident still active",
                    f"{str(row['server_name'])[:100]} is still not reporting a healthy running state.",
                    now,
                ),
            )
    return True


def list_hosting_monitoring_notifications(
    user_id: int,
    *,
    limit: int = 30,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Return only the signed-in customer's recent private hosting alerts."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Notification limit must be between 1 and 100.")
    cutoff = (datetime.now(UTC) - timedelta(days=90)).isoformat()
    with _database(database_path) as connection:
        connection.execute(
            "DELETE FROM hosting_monitoring_notifications WHERE user_id = ? AND created_at < ?",
            (user_id, cutoff),
        )
        rows = connection.execute(
            """
            SELECT notification_id, server_identifier, event_type, title, body,
                   created_at, read_at
            FROM hosting_monitoring_notifications
            WHERE user_id = ?
            ORDER BY created_at DESC, notification_id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]



def claim_discord_hosting_notification(
    *,
    lease_seconds: int = 120,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object] | None:
    """Lease one opted-in alert for private DM delivery to its currently linked Discord identity."""
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 30 <= lease_seconds <= 900:
        raise ValueError("Discord notification lease must be between 30 and 900 seconds.")
    now = datetime.now(UTC)
    now_text = now.isoformat()
    lease_until = (now + timedelta(seconds=lease_seconds)).isoformat()
    token = secrets.token_urlsafe(32)
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT n.notification_id, n.user_id, n.server_identifier, n.event_type,
                   n.title, n.body, n.created_at, g.discord_user_id
            FROM hosting_monitoring_notifications n
            JOIN hosting_monitoring_subscriptions s
              ON s.user_id = n.user_id AND s.server_identifier = n.server_identifier
             AND s.enabled = 1 AND s.notifications_enabled = 1
            JOIN users u ON u.id = n.user_id AND u.active = 1
            JOIN discord_guest_accounts g ON g.user_id = n.user_id
            JOIN discord_pterodactyl_accounts p ON p.discord_user_id = g.discord_user_id
            WHERE n.discord_delivered_at IS NULL
              AND (n.discord_delivery_lease_until IS NULL OR n.discord_delivery_lease_until <= ?)
              AND n.discord_next_delivery_at <= ?
            ORDER BY n.created_at ASC, n.notification_id ASC
            LIMIT 1
            """,
            (now_text, now_text),
        ).fetchone()
        if row is None:
            return None
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_notifications
            SET discord_delivery_token = ?, discord_delivery_discord_user_id = ?,
                discord_delivery_lease_until = ?
            WHERE notification_id = ? AND discord_delivered_at IS NULL
              AND (discord_delivery_lease_until IS NULL OR discord_delivery_lease_until <= ?)
            """,
            (token, row["discord_user_id"], lease_until, row["notification_id"], now_text),
        )
        if cursor.rowcount != 1:
            return None
        result = dict(row)
        result.update({"discord_delivery_token": token, "discord_delivery_lease_until": lease_until})
    return result


def complete_discord_hosting_notification_delivery(
    notification_id: int,
    lease_token: str,
    *,
    delivered: bool,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Complete a DM lease or release it with bounded exponential retry after delivery failure."""
    if isinstance(notification_id, bool) or not isinstance(notification_id, int) or notification_id <= 0:
        raise ValueError("Invalid notification identifier.")
    if not isinstance(lease_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", lease_token):
        raise ValueError("Invalid Discord delivery lease token.")
    if not isinstance(delivered, bool):
        raise ValueError("Delivery result must be boolean.")
    now = datetime.now(UTC)
    now_text = now.isoformat()
    with _database(database_path) as connection:
        if delivered:
            cursor = connection.execute(
                """
                UPDATE hosting_monitoring_notifications
                SET discord_delivered_at = ?, discord_delivery_token = NULL,
                    discord_delivery_discord_user_id = NULL, discord_delivery_lease_until = NULL
                WHERE notification_id = ? AND discord_delivery_token = ?
                  AND discord_delivered_at IS NULL
                  AND discord_delivery_lease_until > ?
                  AND EXISTS (
                      SELECT 1 FROM hosting_monitoring_subscriptions s
                      JOIN users u ON u.id = s.user_id AND u.active = 1
                      JOIN discord_guest_accounts g ON g.user_id = s.user_id
                      JOIN discord_pterodactyl_accounts p ON p.discord_user_id = g.discord_user_id
                      WHERE g.discord_user_id = hosting_monitoring_notifications.discord_delivery_discord_user_id
                        AND s.user_id = hosting_monitoring_notifications.user_id
                        AND s.server_identifier = hosting_monitoring_notifications.server_identifier
                        AND s.enabled = 1 AND s.notifications_enabled = 1
                  )
                """,
                (now_text, notification_id, lease_token, now_text),
            )
        else:
            cursor = connection.execute(
                """
                UPDATE hosting_monitoring_notifications
                SET discord_delivery_attempts = discord_delivery_attempts + 1,
                    discord_next_delivery_at = ?,
                    discord_delivery_token = NULL,
                    discord_delivery_discord_user_id = NULL,
                    discord_delivery_lease_until = NULL
                WHERE notification_id = ? AND discord_delivery_token = ?
                  AND discord_delivered_at IS NULL
                """,
                (
                    (now + timedelta(seconds=min(3600, 60 * (2 ** min(5, _notification_attempts(connection, notification_id)))))).isoformat(),
                    notification_id,
                    lease_token,
                ),
            )
    return cursor.rowcount == 1



def suppress_discord_hosting_notification_delivery(
    notification_id: int,
    lease_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Discard a leased DM when its customer or Discord identity is no longer eligible."""
    if isinstance(notification_id, bool) or not isinstance(notification_id, int) or notification_id <= 0:
        raise ValueError("Invalid notification identifier.")
    if not isinstance(lease_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", lease_token):
        raise ValueError("Invalid Discord delivery lease token.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_notifications
            SET discord_delivered_at = ?, discord_delivery_token = NULL,
                discord_delivery_discord_user_id = NULL,
                discord_delivery_lease_until = NULL
            WHERE notification_id = ? AND discord_delivery_token = ?
              AND discord_delivery_lease_until > ?
              AND discord_delivered_at IS NULL
            """,
            (now, notification_id, lease_token, now),
        )
    return cursor.rowcount == 1


def _notification_attempts(connection: sqlite3.Connection, notification_id: int) -> int:
    row = connection.execute(
        "SELECT discord_delivery_attempts FROM hosting_monitoring_notifications WHERE notification_id = ?",
        (notification_id,),
    ).fetchone()
    return int(row["discord_delivery_attempts"]) if row is not None else 0


def discord_hosting_notification_lease_is_current(
    notification_id: int,
    lease_token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revalidate customer opt-in and the linked Discord identity immediately before sending."""
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT 1
            FROM hosting_monitoring_notifications n
            JOIN hosting_monitoring_subscriptions s
              ON s.user_id = n.user_id AND s.server_identifier = n.server_identifier
             AND s.enabled = 1 AND s.notifications_enabled = 1
            JOIN users u ON u.id = n.user_id AND u.active = 1
            JOIN discord_guest_accounts g ON g.user_id = n.user_id
            JOIN discord_pterodactyl_accounts p ON p.discord_user_id = g.discord_user_id
            WHERE n.notification_id = ? AND n.discord_delivery_token = ?
              AND n.discord_delivery_lease_until > ?
              AND g.discord_user_id = n.discord_delivery_discord_user_id
              AND n.discord_delivered_at IS NULL
            """,
            (notification_id, lease_token, datetime.now(UTC).isoformat()),
        ).fetchone()
    return row is not None

def mark_hosting_monitoring_notification_read(
    user_id: int,
    notification_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Mark an inbox alert read only when it belongs to the calling user."""
    if isinstance(notification_id, bool) or not isinstance(notification_id, int) or notification_id <= 0:
        raise ValueError("Invalid notification identifier.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_notifications
            SET read_at = COALESCE(read_at, ?)
            WHERE notification_id = ? AND user_id = ?
            """,
            (now, notification_id, user_id),
        )
    return cursor.rowcount == 1


def get_hosting_monitoring_scheduler_stats(
    *,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Return bounded, non-customer-identifying scheduler counters for admin health."""
    current = now or datetime.now(UTC)
    now_text = current.astimezone(UTC).isoformat()
    with _database(database_path) as connection:
        counts = connection.execute(
            """
            SELECT
                COUNT(*) AS subscriptions,
                SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS enabled,
                SUM(CASE WHEN enabled = 1 AND next_due_at <= ? THEN 1 ELSE 0 END) AS overdue,
                SUM(CASE WHEN enabled = 1 AND lease_until > ? THEN 1 ELSE 0 END) AS leased,
                MAX(CASE WHEN enabled = 1 AND next_due_at <= ? THEN
                    CAST((julianday(?) - julianday(next_due_at)) * 86400 AS INTEGER)
                    ELSE 0 END) AS maximum_lag_seconds
            FROM hosting_monitoring_subscriptions
            """,
            (now_text, now_text, now_text, now_text),
        ).fetchone()
        provider = connection.execute(
            """
            SELECT retry_after_until, consecutive_failures, last_latency_ms
            FROM hosting_monitoring_provider_state WHERE id = 1
            """
        ).fetchone()
        capacity = connection.execute(
            """
            SELECT COUNT(*) AS active,
                   SUM(CASE WHEN lease_kind = 'on_demand' THEN 1 ELSE 0 END) AS on_demand
            FROM hosting_monitoring_capacity_leases
            WHERE lease_until > ?
            """,
            (now_text,),
        ).fetchone()
    return {
        "subscriptions": int(counts["subscriptions"] or 0),
        "enabled": int(counts["enabled"] or 0),
        "overdue": int(counts["overdue"] or 0),
        "leased": int(counts["leased"] or 0),
        "active_capacity_leases": int(capacity["active"] or 0),
        "active_on_demand": int(capacity["on_demand"] or 0),
        "maximum_lag_seconds": max(0, int(counts["maximum_lag_seconds"] or 0)),
        "provider_retry_after_until": str(provider["retry_after_until"]) if provider and provider["retry_after_until"] else None,
        "provider_consecutive_failures": int(provider["consecutive_failures"]) if provider else 0,
        "provider_last_latency_ms": int(provider["last_latency_ms"]) if provider and provider["last_latency_ms"] is not None else None,
    }


def disable_all_hosting_monitoring_subscriptions(
    user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Revoke all monitoring consent when a customer disconnects their Panel account."""
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        _release_hosting_monitoring_capacity_leases(connection, user_id)
        cursor = connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET enabled = 0, lease_token = NULL, lease_until = NULL, updated_at = ?
            WHERE user_id = ? AND enabled = 1
            """,
            (now, user_id),
        )
    return cursor.rowcount


class DiscordCredentialError(ValueError):
    """Raised when the operator-owned Discord bot credential cannot be stored."""


def save_discord_bot_credential(
    encrypted_token: str,
    *,
    updated_by_user_id: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Store an encrypted Discord bot token for the active administrator-owned bot."""
    if not isinstance(encrypted_token, str) or not encrypted_token or len(encrypted_token) > 4096:
        raise DiscordCredentialError("Invalid Discord credential data.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        admin = connection.execute(
            "SELECT id FROM users WHERE id = ? AND role = 'admin' AND active = 1",
            (updated_by_user_id,),
        ).fetchone()
        if admin is None:
            raise DiscordCredentialError("The settings editor must be an active administrator.")
        connection.execute(
            """
            INSERT INTO discord_bot_credentials (id, encrypted_token, updated_at, updated_by_user_id)
            VALUES (1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                encrypted_token = excluded.encrypted_token,
                updated_at = excluded.updated_at,
                updated_by_user_id = excluded.updated_by_user_id
            """,
            (encrypted_token, now, updated_by_user_id),
        )


def get_discord_bot_credential(
    *, database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, str] | None:
    """Return the encrypted operator credential to trusted server-side callers only."""
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT encrypted_token, updated_at FROM discord_bot_credentials WHERE id = 1"
        ).fetchone()
    if row is None:
        return None
    return {"encrypted_token": str(row["encrypted_token"]), "updated_at": str(row["updated_at"])}


def delete_discord_bot_credential(
    *, database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Remove the stored Discord bot token, reverting to the legacy environment fallback."""
    with _database(database_path) as connection:
        cursor = connection.execute("DELETE FROM discord_bot_credentials WHERE id = 1")
    return cursor.rowcount == 1


class OperatorCredentialError(ValueError):
    """Raised when an operator-owned integration credential cannot be stored."""


def save_operator_credentials(
    encrypted_values: dict[str, str],
    *,
    updated_by_user_id: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Atomically store a batch of encrypted operator credentials."""
    if not isinstance(encrypted_values, dict) or not encrypted_values:
        raise OperatorCredentialError("At least one operator credential is required.")
    encoded: list[tuple[str, str]] = []
    for credential_name, encrypted_value in encrypted_values.items():
        if (
            not isinstance(credential_name, str)
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", credential_name)
            or not isinstance(encrypted_value, str)
            or not encrypted_value
            or len(encrypted_value) > 4096
        ):
            raise OperatorCredentialError("Invalid operator credential data.")
        encoded.append((credential_name, encrypted_value))
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        admin = connection.execute(
            "SELECT id FROM users WHERE id = ? AND role = 'admin' AND active = 1",
            (updated_by_user_id,),
        ).fetchone()
        if admin is None:
            raise OperatorCredentialError("The settings editor must be an active administrator.")
        connection.executemany(
            """
            INSERT INTO operator_credentials
                (credential_name, encrypted_value, updated_at, updated_by_user_id)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(credential_name) DO UPDATE SET
                encrypted_value = excluded.encrypted_value,
                updated_at = excluded.updated_at,
                updated_by_user_id = excluded.updated_by_user_id
            """,
            [(name, value, now, updated_by_user_id) for name, value in encoded],
        )


def save_operator_credential(
    credential_name: str,
    encrypted_value: str,
    *,
    updated_by_user_id: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Store one encrypted operator credential for an active administrator."""
    save_operator_credentials(
        {credential_name: encrypted_value},
        updated_by_user_id=updated_by_user_id,
        database_path=database_path,
    )


def get_operator_credential(
    credential_name: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, str] | None:
    """Return encrypted credential material to trusted server-side callers only."""
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT encrypted_value, updated_at FROM operator_credentials WHERE credential_name = ?",
            (credential_name,),
        ).fetchone()
    if row is None:
        return None
    return {
        "encrypted_value": str(row["encrypted_value"]),
        "updated_at": str(row["updated_at"]),
    }


def get_operator_credentials(
    credential_names: list[str],
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, dict[str, str]]:
    """Read a bounded set of encrypted operator credentials in one SQLite transaction."""
    names = list(dict.fromkeys(credential_names))
    if not names:
        return {}
    placeholders = ",".join("?" for _ in names)
    with _database(database_path) as connection:
        rows = connection.execute(
            f"SELECT credential_name, encrypted_value, updated_at "
            f"FROM operator_credentials WHERE credential_name IN ({placeholders})",
            names,
        ).fetchall()
    return {
        str(row["credential_name"]): {
            "encrypted_value": str(row["encrypted_value"]),
            "updated_at": str(row["updated_at"]),
        }
        for row in rows
    }


def delete_operator_credential(
    credential_name: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Delete one saved operator credential without changing legacy fallbacks."""
    with _database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM operator_credentials WHERE credential_name = ?",
            (credential_name,),
        )
    return cursor.rowcount == 1


def get_application_settings(
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Read persisted application settings without exposing database internals."""
    with _database(database_path) as connection:
        rows = connection.execute(
            "SELECT setting_key, value_json FROM application_settings ORDER BY setting_key"
        ).fetchall()
    values: dict[str, object] = {}
    for row in rows:
        try:
            values[str(row["setting_key"])] = json.loads(str(row["value_json"]))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("A stored application setting is not valid JSON.") from exc
    return values


def update_application_settings(
    values: dict[str, object],
    *,
    updated_by_user_id: int | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Persist a validated batch of non-secret application settings atomically."""
    if not isinstance(values, dict) or not values:
        raise ValueError("At least one application setting is required.")
    encoded: list[tuple[str, str]] = []
    for key, value in values.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,119}", key):
            raise ValueError("An application setting name is invalid.")
        try:
            serialized = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Application setting '{key}' is not a valid JSON value.") from exc
        if len(serialized.encode("utf-8")) > 8192:
            raise ValueError(f"Application setting '{key}' is too large.")
        encoded.append((key, serialized))
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        if updated_by_user_id is not None:
            owner = connection.execute(
                "SELECT id FROM users WHERE id = ? AND role = 'admin' AND active = 1",
                (updated_by_user_id,),
            ).fetchone()
            if owner is None:
                raise ValueError("The settings editor must be an active administrator.")

        # Any change to the power-action trust boundary invalidates outstanding
        # Pterodactyl power approvals in the same transaction as the setting update.
        power_policy_keys = {
            "hosting.customer_power_actions_enabled",
            "modules.hosting_support",
            "hosting.panel_url",
            "modules.discord",
            "discord.dm_support_enabled",
        }
        current_values = {
            str(row["setting_key"]): str(row["value_json"])
            for row in connection.execute(
                "SELECT setting_key, value_json FROM application_settings "
                "WHERE setting_key IN (?, ?, ?, ?, ?)",
                tuple(power_policy_keys),
            ).fetchall()
        }
        policy_changed = any(
            key in power_policy_keys and current_values.get(key) != value
            for key, value in encoded
        )

        connection.executemany(
            """
            INSERT INTO application_settings
                (setting_key, value_json, updated_at, updated_by_user_id)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(setting_key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at,
                updated_by_user_id = excluded.updated_by_user_id
            """,
            [(key, value, now, updated_by_user_id) for key, value in encoded],
        )
        if policy_changed:
            pending = connection.execute(
                "SELECT approval_id FROM approval_requests "
                "WHERE status IN ('pending', 'approved') "
                "AND json_extract(intent_json, '$.operation') LIKE 'pterodactyl.server.%' "
            ).fetchall()
            connection.execute(
                """
                UPDATE approval_requests
                SET status = 'invalidated', decided_at = ?, decided_by_user_id = NULL
                WHERE status IN ('pending', 'approved')
                  AND json_extract(intent_json, '$.operation') LIKE 'pterodactyl.server.%'
                """,
                (now,),
            )
            connection.executemany(
                """
                INSERT INTO approval_events
                    (approval_id, actor_user_id, event_type, occurred_at, reason)
                VALUES (?, ?, 'invalidated', ?, 'policy_changed')
                """,
                [(str(row["approval_id"]), updated_by_user_id, now) for row in pending],
            )
    return {key: json.loads(value) for key, value in encoded}



_MAX_OPERATIONAL_ALERTS = 500
_ALERT_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,119}$")
_ALERT_CODE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,79}$")
_ALERT_COMPONENT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
_ALERT_COMPONENTS = {"app", "backup", "database", "discord", "llm", "model", "performance", "scheduler", "service", "storage", "web"}
_ALERT_CODES = {"degraded", "high_cpu", "model_unavailable", "queue_stuck", "request_failed", "startup_failed", "timeout", "unavailable"}


def record_operational_alert(
    alert_key: str,
    alert_code: str,
    component: str,
    severity: str,
    active: bool,
    *,
    cooldown_seconds: int = 300,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Persist an alert transition, suppressing repeats until its cooldown expires.

    Only stable operational identifiers and timestamps are stored. Human-readable
    messages, customer identifiers and arbitrary diagnostic payloads are excluded.
    """
    if not isinstance(alert_code, str) or not _ALERT_CODE_PATTERN.fullmatch(alert_code):
        raise ValueError("Invalid operational alert code.")
    if not isinstance(component, str) or not _ALERT_COMPONENT_PATTERN.fullmatch(component) or component not in _ALERT_COMPONENTS:
        raise ValueError("Invalid operational alert component.")
    if alert_code not in _ALERT_CODES:
        raise ValueError("Unknown operational alert code.")
    # Derive identity only from the validated operational component/code pair.
    # This prevents customer, server or other resource identifiers being stored.
    expected_alert_key = f"{component}.{alert_code}"
    if not isinstance(alert_key, str) or not _ALERT_KEY_PATTERN.fullmatch(alert_key) or alert_key != expected_alert_key:
        raise ValueError("Operational alert key must match its component and alert code.")
    if not isinstance(severity, str) or severity not in {"info", "warning", "critical"}:
        raise ValueError("Invalid operational alert severity.")
    if not isinstance(active, bool):
        raise ValueError("Operational alert state must be boolean.")
    if isinstance(cooldown_seconds, bool) or not isinstance(cooldown_seconds, int) or not 0 <= cooldown_seconds <= 86400:
        raise ValueError("Invalid operational alert cooldown.")

    now = datetime.now(UTC)
    now_text = now.isoformat()
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM operational_alerts WHERE alert_key = ?", (alert_key,)
        ).fetchone()
        event_type: str | None = None
        if active:
            if row is None:
                # Prune recovered episodes first; never evict an active alert.
                count = int(connection.execute("SELECT COUNT(*) FROM operational_alerts").fetchone()[0])
                if count >= _MAX_OPERATIONAL_ALERTS:
                    excess = count - _MAX_OPERATIONAL_ALERTS + 1
                    connection.execute(
                        "DELETE FROM operational_alerts WHERE alert_key IN ("
                        "SELECT alert_key FROM operational_alerts WHERE status = 'recovered' "
                        "ORDER BY last_seen_at ASC, alert_key ASC LIMIT ?)",
                        (excess,),
                    )
                    remaining = int(connection.execute("SELECT COUNT(*) FROM operational_alerts").fetchone()[0])
                    if remaining >= _MAX_OPERATIONAL_ALERTS:
                        raise RuntimeError("Operational alert capacity reached; no recovered alerts are available to prune.")
                event_type = "opened"
                connection.execute(
                    """
                    INSERT INTO operational_alerts
                        (alert_key, alert_code, component, severity, status,
                         first_seen_at, last_seen_at, last_event_at, occurrence_count)
                    VALUES (?, ?, ?, ?, 'active', ?, ?, ?, 1)
                    """,
                    (alert_key, alert_code, component, severity, now_text, now_text, now_text),
                )
            else:
                was_active = row["status"] == "active"
                try:
                    last_event = datetime.fromisoformat(str(row["last_event_at"]))
                    due = (now - last_event).total_seconds() >= cooldown_seconds
                except (TypeError, ValueError):
                    due = True
                if not was_active:
                    event_type = "opened"
                    connection.execute(
                        """
                        UPDATE operational_alerts
                        SET alert_code=?, component=?, severity=?, status='active',
                            first_seen_at=?, last_seen_at=?, last_event_at=?, occurrence_count=1
                        WHERE alert_key=?
                        """,
                        (alert_code, component, severity, now_text, now_text, now_text, alert_key),
                    )

                    # A reopened incident is a new episode and needs a fresh acknowledgement.
                    connection.execute(
                        "DELETE FROM operational_alert_acknowledgements WHERE alert_key=?",
                        (alert_key,),
                    )
                else:
                    if due:
                        event_type = "reminded"
                    connection.execute(
                        """
                        UPDATE operational_alerts
                        SET alert_code=?, component=?, severity=?, last_seen_at=?,
                            last_event_at=CASE WHEN ? THEN ? ELSE last_event_at END,
                            occurrence_count=occurrence_count + 1
                        WHERE alert_key=?
                        """,
                        (alert_code, component, severity, now_text, int(due), now_text, alert_key),
                    )
        elif row is not None and row["status"] == "active":
            event_type = "recovered"
            connection.execute(
                "UPDATE operational_alerts SET status='recovered', last_seen_at=?, last_event_at=? WHERE alert_key=?",
                (now_text, now_text, alert_key),
            )

        if event_type is not None:
            connection.execute(
                """
                INSERT INTO operational_alert_events
                    (alert_key, alert_code, component, severity, event_type, occurred_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (alert_key, alert_code, component, severity, event_type, now_text),
            )
            connection.execute(
                """
                DELETE FROM operational_alert_events
                WHERE id NOT IN (
                    SELECT id FROM operational_alert_events ORDER BY id DESC LIMIT 1000
                )
                """
            )
        current = connection.execute(
            "SELECT status, occurrence_count, first_seen_at, last_seen_at "
            "FROM operational_alerts WHERE alert_key = ?", (alert_key,)
        ).fetchone()
        return {
            "status": str(current["status"]) if current else "recovered",
            "event": event_type,
            "emitted": event_type is not None,
            "occurrence_count": int(current["occurrence_count"]) if current else 0,
            "first_seen_at": str(current["first_seen_at"]) if current else None,
            "last_seen_at": str(current["last_seen_at"]) if current else None,
        }



def acknowledge_operational_alert(alert_key: str, acknowledged_by_user_id: int, *, database_path: Path = DEFAULT_DATABASE_PATH) -> dict[str, object]:
    """Record an administrator acknowledgement for an active operational alert."""
    if not isinstance(alert_key, str) or not _ALERT_KEY_PATTERN.fullmatch(alert_key):
        raise ValueError("Invalid operational alert key.")
    if isinstance(acknowledged_by_user_id, bool) or not isinstance(acknowledged_by_user_id, int) or acknowledged_by_user_id <= 0:
        raise ValueError("Invalid acknowledging user.")
    acknowledged_at = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        alert = connection.execute("SELECT status FROM operational_alerts WHERE alert_key=?", (alert_key,)).fetchone()
        if alert is None:
            raise LookupError("Operational alert not found.")
        if alert["status"] != "active":
            raise ValueError("Only active operational alerts can be acknowledged.")
        connection.execute(
            "INSERT INTO operational_alert_acknowledgements (alert_key, acknowledged_by_user_id, acknowledged_at) VALUES (?, ?, ?) ON CONFLICT(alert_key) DO NOTHING",
            (alert_key, acknowledged_by_user_id, acknowledged_at),
        )
        row = connection.execute(
            "SELECT acknowledged_by_user_id, acknowledged_at FROM operational_alert_acknowledgements WHERE alert_key=?",
            (alert_key,),
        ).fetchone()
        return {
            "alert_key": alert_key,
            "acknowledged_by_user_id": int(row["acknowledged_by_user_id"]),
            "acknowledged_at": str(row["acknowledged_at"]),
        }

def list_operational_alerts(
    *,
    active_only: bool = False,
    limit: int = 100,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Return bounded operational alert history without free-form diagnostic content."""
    if not isinstance(active_only, bool):
        raise ValueError("active_only must be boolean.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("Alert history limit must be between 1 and 500.")
    where = "WHERE status='active'" if active_only else ""
    with _database(database_path) as connection:
        rows = connection.execute(
            f"SELECT alert_key, alert_code, component, severity, status, first_seen_at, "
            f"last_seen_at, occurrence_count FROM operational_alerts {where} "
            "ORDER BY last_seen_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        results = [dict(row) for row in rows]
        for item in results:
            ack = connection.execute(
                "SELECT acknowledged_by_user_id, acknowledged_at FROM operational_alert_acknowledgements WHERE alert_key=?",
                (item["alert_key"],),
            ).fetchone()
            item["acknowledged_by_user_id"] = int(ack["acknowledged_by_user_id"]) if ack else None
            item["acknowledged_at"] = str(ack["acknowledged_at"]) if ack else None
        return results


def create_discord_staff_grant(
    *,
    discord_user_id: str,
    tenant_id: str,
    role: str = "staff",
    scope: str,
    resource_ids: list[str] | tuple[str, ...] | set[str],
    capabilities: list[str] | tuple[str, ...] | set[str],
    granted_by_admin_user_id: int,
    reason: str,
    expires_at: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Create one explicit staff grant after validating its complete authority scope."""
    if not isinstance(discord_user_id, str) or not re.fullmatch(r"[0-9]{1,20}", discord_user_id):
        raise ValueError("A valid immutable Discord user ID is required.")
    if not isinstance(tenant_id, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", tenant_id):
        raise ValueError("A valid tenant must be a verified numeric Game Panel customer account ID.")
    if not isinstance(role, str) or role not in {"owner", "admin", "staff"}:
        raise ValueError("Unsupported Discord staff role.")
    if not isinstance(scope, str) or scope not in {"all", "selected"}:
        raise ValueError("Unsupported Discord staff scope. Delegated grants are unavailable until grantor-authority enforcement is connected.")
    if not isinstance(reason, str):
        raise ValueError("A grant reason is required.")
    reason = re.sub(r"[\x00-\x1f\x7f]+", " ", reason).strip()[:500]
    if not reason:
        raise ValueError("A grant reason is required.")
    if not isinstance(resource_ids, (list, tuple, set)):
        raise ValueError("Resource scope must be a collection of exact server IDs.")
    if any(not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", item) for item in resource_ids):
        raise ValueError("Invalid server resource identifier.")
    resources = sorted(set(resource_ids))
    if scope == "all" and resources:
        raise ValueError("All-server grants must not carry a resource allowlist.")
    if scope == "selected" and not resources:
        raise ValueError("Selected grants require at least one exact server.")
    if len(resources) > 500:
        raise ValueError("A staff grant cannot include more than 500 selected servers.")
    if not isinstance(capabilities, (list, tuple, set)):
        raise ValueError("Capabilities must be a collection.")
    if any(
        not isinstance(item, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{1,63}", item)
        for item in capabilities
    ):
        raise ValueError("At least one valid capability is required.")
    caps = sorted(set(capabilities))
    if not caps or len(caps) > 32:
        raise ValueError("At least one valid capability is required.")
    if isinstance(granted_by_admin_user_id, bool) or not isinstance(granted_by_admin_user_id, int) or granted_by_admin_user_id < 1:
        raise ValueError("A valid granting administrator is required.")
    now = datetime.now(UTC)
    if expires_at is not None:
        if not isinstance(expires_at, datetime) or expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("Grant expiry must include a timezone.")
        expires_at = expires_at.astimezone(UTC)
        if expires_at <= now or expires_at > now + timedelta(days=365):
            raise ValueError("Grant expiry must be within the next 365 days.")
    grant_id = secrets.token_urlsafe(24)
    created_at = now.isoformat()
    expires_text = expires_at.isoformat() if expires_at else None
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        admin = connection.execute(
            "SELECT role, active FROM users WHERE id = ?",
            (granted_by_admin_user_id,),
        ).fetchone()
        if admin is None or not bool(admin["active"]) or str(admin["role"]) != "admin":
            raise ValueError("Only an active Orinoco administrator can grant staff access.")
        connection.execute(
            """
            INSERT INTO discord_staff_grants (
                grant_id, discord_user_id, tenant_id, role, scope, resource_ids_json,
                capabilities_json, granted_by_admin_user_id, reason, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                grant_id, discord_user_id, tenant_id, role, scope,
                json.dumps(resources, separators=(",", ":")),
                json.dumps(caps, separators=(",", ":")),
                granted_by_admin_user_id, reason, created_at, expires_text,
            ),
        )
        connection.execute(
            """
            INSERT INTO discord_staff_grant_events
                (grant_id, actor_admin_user_id, event_type, reason, occurred_at)
            VALUES (?, ?, 'created', ?, ?)
            """,
            (grant_id, granted_by_admin_user_id, reason, created_at),
        )
    return {
        "grant_id": grant_id, "discord_user_id": discord_user_id,
        "tenant_id": tenant_id, "role": role, "scope": scope, "resource_ids": resources,
        "capabilities": caps, "granted_by_admin_user_id": granted_by_admin_user_id,
        "reason": reason, "created_at": created_at, "expires_at": expires_text,
        "revoked_at": None,
    }


def list_discord_staff_grants(
    *,
    tenant_id: str | None = None,
    discord_user_id: str | None = None,
    include_revoked: bool = True,
    limit: int = 200,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Return a bounded staff-grant catalogue; callers must enforce admin access."""
    if not isinstance(include_revoked, bool):
        raise ValueError("include_revoked must be boolean.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("Staff grant limit must be between 1 and 500.")
    clauses: list[str] = []
    values: list[object] = []
    if discord_user_id is not None:
        if not isinstance(discord_user_id, str) or not re.fullmatch(r"[0-9]{1,20}", discord_user_id):
            raise ValueError("Invalid immutable Discord user ID.")
        clauses.append("discord_user_id = ?")
        values.append(discord_user_id)
    if tenant_id is not None:
        if not isinstance(tenant_id, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", tenant_id):
            raise ValueError("Invalid numeric Game Panel customer account ID.")
        clauses.append("tenant_id = ?")
        values.append(tenant_id)
    if not include_revoked:
        clauses.append("revoked_at IS NULL")
        clauses.append("(expires_at IS NULL OR expires_at > ?)")
        values.append(datetime.now(UTC).isoformat())
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with _database(database_path) as connection:
        rows = connection.execute(
            "SELECT grant_id, discord_user_id, tenant_id, role, scope, resource_ids_json, "
            "capabilities_json, granted_by_admin_user_id, reason, created_at, expires_at, revoked_at "
            f"FROM discord_staff_grants {where} ORDER BY created_at DESC LIMIT ?",
            (*values, limit),
        ).fetchall()
    result: list[dict[str, object]] = []
    for row in rows:
        result.append({
            "grant_id": str(row["grant_id"]),
            "discord_user_id": str(row["discord_user_id"]),
            "tenant_id": str(row["tenant_id"]),
            "role": str(row["role"]),
            "scope": str(row["scope"]),
            "resource_ids": json.loads(str(row["resource_ids_json"])),
            "capabilities": json.loads(str(row["capabilities_json"])),
            "granted_by_admin_user_id": int(row["granted_by_admin_user_id"]),
            "reason": str(row["reason"]),
            "created_at": str(row["created_at"]),
            "expires_at": str(row["expires_at"]) if row["expires_at"] else None,
            "revoked_at": str(row["revoked_at"]) if row["revoked_at"] else None,
        })
    return result


def revoke_discord_staff_grant(
    grant_id: str,
    *,
    revoked_by_admin_user_id: int,
    reason: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Immediately revoke one grant and append a non-secret audit event atomically."""
    if not isinstance(grant_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", grant_id):
        raise ValueError("Invalid staff grant reference.")
    if not isinstance(reason, str):
        raise ValueError("A revocation reason is required.")
    reason = re.sub(r"[\x00-\x1f\x7f]+", " ", reason).strip()[:500]
    if not reason:
        raise ValueError("A revocation reason is required.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        admin = connection.execute(
            "SELECT role, active FROM users WHERE id = ?",
            (revoked_by_admin_user_id,),
        ).fetchone()
        if admin is None or not bool(admin["active"]) or str(admin["role"]) != "admin":
            raise ValueError("Only an active Orinoco administrator can revoke staff access.")
        cursor = connection.execute(
            "UPDATE discord_staff_grants SET revoked_at = ? WHERE grant_id = ? AND revoked_at IS NULL",
            (now, grant_id),
        )
        if cursor.rowcount:
            connection.execute(
                """
                INSERT INTO discord_staff_grant_events
                    (grant_id, actor_admin_user_id, event_type, reason, occurred_at)
                VALUES (?, ?, 'revoked', ?, ?)
                """,
                (grant_id, revoked_by_admin_user_id, reason, now),
            )
        return cursor.rowcount == 1


def list_discord_staff_grant_events(
    grant_id: str,
    *,
    limit: int = 100,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Return bounded, non-secret grant lifecycle audit for one exact grant."""
    if not isinstance(grant_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", grant_id):
        raise ValueError("Invalid staff grant reference.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("Staff grant audit limit must be between 1 and 200.")
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT event_id, grant_id, actor_admin_user_id, event_type, reason, occurred_at
            FROM discord_staff_grant_events
            WHERE grant_id = ?
            ORDER BY event_id DESC LIMIT ?
            """,
            (grant_id, limit),
        ).fetchall()
    return [
        {
            "event_id": int(row["event_id"]),
            "grant_id": str(row["grant_id"]),
            "actor_admin_user_id": int(row["actor_admin_user_id"]),
            "event_type": str(row["event_type"]),
            "reason": str(row["reason"]),
            "occurred_at": str(row["occurred_at"]),
        }
        for row in reversed(rows)
    ]


def record_discord_staff_access_event(
    *,
    discord_user_id: str,
    guild_id: str | None,
    command_name: str,
    capability: str,
    tenant_id: str | None = None,
    server_identifier: str | None = None,
    outcome: str,
    reason_code: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Append a bounded, content-free audit event for one Discord staff access check."""
    if not isinstance(discord_user_id, str) or not re.fullmatch(r"[0-9]{1,20}", discord_user_id):
        raise ValueError("Invalid Discord staff actor identifier.")
    if guild_id is not None and (
        not isinstance(guild_id, str) or not re.fullmatch(r"[0-9]{1,20}", guild_id)
    ):
        raise ValueError("Invalid Discord guild identifier.")
    if not isinstance(command_name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", command_name):
        raise ValueError("Invalid Discord staff command name.")
    if not isinstance(capability, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", capability):
        raise ValueError("Invalid Discord staff capability.")
    if tenant_id is not None and (
        not isinstance(tenant_id, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", tenant_id)
    ):
        raise ValueError("Invalid Discord staff tenant identifier.")
    if server_identifier is not None and (
        not isinstance(server_identifier, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", server_identifier)
    ):
        raise ValueError("Invalid Discord staff server identifier.")
    if not isinstance(outcome, str) or outcome not in {"allowed", "denied", "error"}:
        raise ValueError("Invalid Discord staff access outcome.")
    if not isinstance(reason_code, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", reason_code):
        raise ValueError("Invalid Discord staff access reason code.")
    occurred_at = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO discord_staff_access_events (
                discord_user_id, guild_id, command_name, capability,
                tenant_id, server_identifier, outcome, reason_code, occurred_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                discord_user_id, guild_id, command_name, capability,
                tenant_id, server_identifier, outcome, reason_code, occurred_at,
            ),
        )
        connection.execute(
            """
            DELETE FROM discord_staff_access_events
            WHERE event_id NOT IN (
                SELECT event_id FROM discord_staff_access_events
                ORDER BY event_id DESC LIMIT 10000
            )
            """
        )
        return int(cursor.lastrowid)


def list_discord_staff_access_events(
    *,
    discord_user_id: str | None = None,
    tenant_id: str | None = None,
    limit: int = 100,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """Return bounded, non-secret Discord staff access audit events."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("Discord staff audit limit must be between 1 and 500.")
    clauses: list[str] = []
    values: list[object] = []
    if discord_user_id is not None:
        if not isinstance(discord_user_id, str) or not re.fullmatch(r"[0-9]{1,20}", discord_user_id):
            raise ValueError("Invalid Discord staff actor identifier.")
        clauses.append("discord_user_id = ?")
        values.append(discord_user_id)
    if tenant_id is not None:
        if not isinstance(tenant_id, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", tenant_id):
            raise ValueError("Invalid Discord staff tenant identifier.")
        clauses.append("tenant_id = ?")
        values.append(tenant_id)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with _database(database_path) as connection:
        rows = connection.execute(
            "SELECT event_id, discord_user_id, guild_id, command_name, capability, "
            "tenant_id, server_identifier, outcome, reason_code, occurred_at "
            f"FROM discord_staff_access_events {where} ORDER BY event_id DESC LIMIT ?",
            (*values, limit),
        ).fetchall()
    return [dict(row) for row in rows]
