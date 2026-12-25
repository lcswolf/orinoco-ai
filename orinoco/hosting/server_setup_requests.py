"""Durable, tenant-isolated customer requests for new game server setups.

This module stores requests only. It never imports software into the Game Panel,
executes install scripts, or provisions/changes a customer server.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import unicodedata
from datetime import UTC, datetime
from typing import Any

from orinoco.db import _database, get_database_path

ACTIVE_STATUSES = (
    "submitted",
    "needs_information",
    "candidate_review",
    "awaiting_admin_approval",
    "ready_for_game_panel",
    "pending_verification",
    "blocked",
)
TERMINAL_STATUSES = ("available", "declined", "cancelled")
MAX_OPEN_REQUESTS_PER_CUSTOMER = 20
MAX_MESSAGES_PER_REQUEST = 100
ALL_STATUSES = ACTIVE_STATUSES + TERMINAL_STATUSES
_CUSTOMER_STATUS = {
    "submitted": "submitted",
    "needs_information": "more_information_needed",
    "candidate_review": "under_review",
    "awaiting_admin_approval": "under_review",
    "ready_for_game_panel": "being_prepared",
    "pending_verification": "being_prepared",
    "blocked": "under_review",
    "available": "available",
    "declined": "closed",
    "cancelled": "cancelled",
}
_FIELD_LIMITS = {
    "game": 120,
    "edition": 80,
    "version": 80,
    "runtime": 80,
    "mod_loader": 100,
    "details": 2000,
}


class ServerSetupRequestError(ValueError):
    """Raised when a customer setup request is invalid or unavailable."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _clean(value: object, field: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise ServerSetupRequestError(f"{field.replace('_', ' ').capitalize()} must be text.")
    value = unicodedata.normalize("NFKC", value).strip()
    if len(value) > _FIELD_LIMITS[field]:
        raise ServerSetupRequestError(f"{field.replace('_', ' ').capitalize()} is too long.")
    if required and not value:
        raise ServerSetupRequestError(f"Please provide the {field.replace('_', ' ')}.")
    if any(unicodedata.category(char) in {"Cc", "Cs"} and char not in "\n\t" for char in value):
        raise ServerSetupRequestError(f"{field.replace('_', ' ').capitalize()} contains unsupported characters.")
    return value


def _normalise(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value).casefold()
    return "".join(char for char in folded if char.isalnum())


def _request_key(game: str, edition: str, version: str) -> str:
    raw = "\x1f".join((_normalise(game), _normalise(edition), _normalise(version)))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _ensure_schema(database_path=None) -> None:
    with _database(database_path or get_database_path()) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_server_setup_requests (
                request_id TEXT PRIMARY KEY CHECK(length(request_id) = 32),
                owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                request_key TEXT NOT NULL CHECK(length(request_key) = 64),
                game TEXT NOT NULL,
                edition TEXT NOT NULL DEFAULT '',
                version TEXT NOT NULL DEFAULT '',
                runtime TEXT NOT NULL DEFAULT '',
                mod_loader TEXT NOT NULL DEFAULT '',
                details TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL CHECK(status IN (
                    'submitted','needs_information','candidate_review',
                    'awaiting_admin_approval','ready_for_game_panel',
                    'pending_verification','blocked','available','declined','cancelled'
                )),
                admin_notes TEXT NOT NULL DEFAULT '',
                verification_note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        request_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(customer_server_setup_requests)").fetchall()
        }
        if "verification_note" not in request_columns:
            connection.execute(
                "ALTER TABLE customer_server_setup_requests "
                "ADD COLUMN verification_note TEXT NOT NULL DEFAULT ''"
            )
        for column, declaration in (
            ("definition_catalogue_id", "TEXT"),
            ("definition_version_id", "INTEGER"),
            ("definition_sha256", "TEXT"),
        ):
            if column not in request_columns:
                connection.execute(
                    f"ALTER TABLE customer_server_setup_requests ADD COLUMN {column} {declaration}"
                )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_server_setup_open_dedupe
            ON customer_server_setup_requests(owner_user_id, request_key)
            WHERE status NOT IN ('available','declined','cancelled')
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_server_setup_owner_updated
            ON customer_server_setup_requests(owner_user_id, updated_at DESC)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_server_setup_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL REFERENCES customer_server_setup_requests(request_id) ON DELETE CASCADE,
                owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                sender_role TEXT NOT NULL CHECK(sender_role IN ('customer','admin')),
                body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 2000),
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_server_setup_messages_request
            ON customer_server_setup_messages(request_id, id)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_server_setup_definition_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL CHECK(length(request_id) = 32),
                actor_user_id INTEGER NOT NULL CHECK(actor_user_id > 0),
                action TEXT NOT NULL CHECK(action = 'definition_attached'),
                catalogue_id TEXT NOT NULL,
                definition_version_id INTEGER NOT NULL CHECK(definition_version_id > 0),
                definition_sha256 TEXT NOT NULL CHECK(length(definition_sha256) = 64),
                previous_status TEXT NOT NULL,
                new_status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_setup_definition_audit_no_update
            BEFORE UPDATE ON customer_server_setup_definition_audit
            BEGIN
                SELECT RAISE(ABORT, 'setup definition audit is append-only');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_setup_definition_audit_no_delete
            BEFORE DELETE ON customer_server_setup_definition_audit
            BEGIN
                SELECT RAISE(ABORT, 'setup definition audit is append-only');
            END
            """
        )


def _customer_view(row: sqlite3.Row, messages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "request_id": str(row["request_id"]),
        "game": str(row["game"]),
        "edition": str(row["edition"]),
        "version": str(row["version"]),
        "runtime": str(row["runtime"]),
        "mod_loader": str(row["mod_loader"]),
        "details": str(row["details"]),
        "status": _CUSTOMER_STATUS.get(str(row["status"]), "under_review"),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "messages": messages or [],
    }


def create_customer_request(
    owner_user_id: int,
    *,
    game: str,
    edition: str = "",
    version: str = "",
    runtime: str = "",
    mod_loader: str = "",
    details: str = "",
    database_path=None,
) -> dict[str, Any]:
    if isinstance(owner_user_id, bool) or not isinstance(owner_user_id, int) or owner_user_id <= 0:
        raise ServerSetupRequestError("A signed-in customer account is required.")
    values = {
        "game": _clean(game, "game", required=True),
        "edition": _clean(edition, "edition"),
        "version": _clean(version, "version"),
        "runtime": _clean(runtime, "runtime"),
        "mod_loader": _clean(mod_loader, "mod_loader"),
        "details": _clean(details, "details"),
    }
    key = _request_key(values["game"], values["edition"], values["version"])
    now = _now()
    _ensure_schema(database_path)
    with _database(database_path or get_database_path()) as connection:
        existing = connection.execute(
            """
            SELECT * FROM customer_server_setup_requests
            WHERE owner_user_id=? AND request_key=?
              AND status NOT IN ('available','declined','cancelled')
            """,
            (owner_user_id, key),
        ).fetchone()
        if existing is not None:
            return {"request": _customer_view(existing), "duplicate": True}
        open_count = connection.execute(
            """
            SELECT COUNT(*) FROM customer_server_setup_requests
            WHERE owner_user_id=? AND status NOT IN ('available','declined','cancelled')
            """,
            (owner_user_id,),
        ).fetchone()[0]
        if int(open_count) >= MAX_OPEN_REQUESTS_PER_CUSTOMER:
            raise ServerSetupRequestError("You have reached the limit of 20 open game server setup requests.")
        request_id = secrets.token_hex(16)
        try:
            connection.execute(
                """
                INSERT INTO customer_server_setup_requests
                (request_id, owner_user_id, request_key, game, edition, version,
                 runtime, mod_loader, details, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'submitted', ?, ?)
                """,
                (request_id, owner_user_id, key, values["game"], values["edition"],
                 values["version"], values["runtime"], values["mod_loader"],
                 values["details"], now, now),
            )
        except sqlite3.IntegrityError:
            existing = connection.execute(
                """
                SELECT * FROM customer_server_setup_requests
                WHERE owner_user_id=? AND request_key=?
                  AND status NOT IN ('available','declined','cancelled')
                """,
                (owner_user_id, key),
            ).fetchone()
            if existing is None:
                raise
            return {"request": _customer_view(existing), "duplicate": True}
        row = connection.execute(
            "SELECT * FROM customer_server_setup_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
    return {"request": _customer_view(row), "duplicate": False}


def list_customer_requests(owner_user_id: int, *, database_path=None) -> list[dict[str, Any]]:
    _ensure_schema(database_path)
    with _database(database_path or get_database_path()) as connection:
        rows = connection.execute(
            """
            SELECT * FROM customer_server_setup_requests
            WHERE owner_user_id=? ORDER BY updated_at DESC LIMIT 100
            """,
            (owner_user_id,),
        ).fetchall()
        result = []
        for row in rows:
            messages = connection.execute(
                """
                SELECT sender_role, body, created_at
                FROM customer_server_setup_messages
                WHERE request_id=? AND owner_user_id=?
                ORDER BY id LIMIT 100
                """,
                (row["request_id"], owner_user_id),
            ).fetchall()
            result.append(_customer_view(row, [dict(item) for item in messages]))
    return result


def add_customer_clarification(
    owner_user_id: int,
    request_id: str,
    body: str,
    *,
    database_path=None,
) -> dict[str, Any]:
    message = _clean(body, "details", required=True)
    if not re.fullmatch(r"[a-f0-9]{32}", request_id or ""):
        raise ServerSetupRequestError("That request could not be found.")
    _ensure_schema(database_path)
    now = _now()
    with _database(database_path or get_database_path()) as connection:
        row = connection.execute(
            """
            SELECT * FROM customer_server_setup_requests
            WHERE request_id=? AND owner_user_id=?
            """,
            (request_id, owner_user_id),
        ).fetchone()
        if row is None:
            raise ServerSetupRequestError("That request could not be found.")
        if str(row["status"]) in TERMINAL_STATUSES:
            raise ServerSetupRequestError("This request is closed and can no longer be updated.")
        message_count = connection.execute(
            "SELECT COUNT(*) FROM customer_server_setup_messages WHERE request_id=?",
            (request_id,),
        ).fetchone()[0]
        if int(message_count) >= MAX_MESSAGES_PER_REQUEST:
            raise ServerSetupRequestError("This request has reached its message limit.")
        connection.execute(
            """
            INSERT INTO customer_server_setup_messages
            (request_id, owner_user_id, sender_role, body, created_at)
            VALUES (?, ?, 'customer', ?, ?)
            """,
            (request_id, owner_user_id, message, now),
        )
        connection.execute(
            "UPDATE customer_server_setup_requests SET updated_at=? WHERE request_id=?",
            (now, request_id),
        )
        updated = connection.execute(
            "SELECT * FROM customer_server_setup_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
    return _customer_view(updated)


def list_admin_requests(*, status: str | None = None, database_path=None) -> list[dict[str, Any]]:
    if status is not None and status not in ALL_STATUSES:
        raise ServerSetupRequestError("Choose a valid request status.")
    _ensure_schema(database_path)
    with _database(database_path or get_database_path()) as connection:
        if status is None:
            rows = connection.execute(
                "SELECT * FROM customer_server_setup_requests ORDER BY updated_at DESC LIMIT 500"
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM customer_server_setup_requests WHERE status=? ORDER BY updated_at DESC LIMIT 500",
                (status,),
            ).fetchall()
        result = []
        for row in rows:
            messages = connection.execute(
                """
                SELECT sender_role, body, created_at
                FROM customer_server_setup_messages
                WHERE request_id=? ORDER BY id LIMIT 100
                """,
                (row["request_id"],),
            ).fetchall()
            result.append({
                **_customer_view(row, [dict(item) for item in messages]),
                "owner_user_id": int(row["owner_user_id"]),
                "request_key": str(row["request_key"]),
                "internal_status": str(row["status"]),
                "admin_notes": str(row["admin_notes"]),
                "verification_note": str(row["verification_note"]),
            })
    return result


def attach_validated_definition(
    request_id: str,
    *,
    catalogue_id: str,
    version_id: int,
    sha256: str,
    actor_user_id: int,
    database_path=None,
) -> dict[str, Any]:
    """Attach an exact validated definition with atomic status and audit writes."""
    if not re.fullmatch(r"[a-f0-9]{32}", request_id or ""):
        raise ServerSetupRequestError("That request could not be found.")
    if not isinstance(catalogue_id, str) or not re.fullmatch(r"(?:[0-9]{1,20}|custom-[a-f0-9]{32})", catalogue_id):
        raise ServerSetupRequestError("Choose a valid trusted catalogue definition.")
    if isinstance(version_id, bool) or not isinstance(version_id, int) or version_id <= 0:
        raise ServerSetupRequestError("Choose a valid definition version.")
    if not isinstance(sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", sha256):
        raise ServerSetupRequestError("The definition checksum is invalid.")
    if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0:
        raise ServerSetupRequestError("A verified administrator identity is required.")

    _ensure_schema(database_path)
    from orinoco.egg_catalogue import _ensure_definition_store, validate_egg_definition
    _ensure_definition_store(database_path)
    with _database(database_path or get_database_path()) as connection:
        request = connection.execute(
            "SELECT * FROM customer_server_setup_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if request is None:
            raise ServerSetupRequestError("That request could not be found.")
        actor = connection.execute(
            "SELECT id FROM users WHERE id=? AND role='admin' AND active=1",
            (actor_user_id,),
        ).fetchone()
        if actor is None:
            raise ServerSetupRequestError("A verified administrator identity is required.")
        if str(request["status"]) in TERMINAL_STATUSES:
            raise ServerSetupRequestError("Closed requests cannot be linked to a definition.")
        definition = connection.execute(
            "SELECT definition_json, sha256 FROM egg_definition_versions "
            "WHERE catalogue_id=? AND id=?",
            (catalogue_id, version_id),
        ).fetchone()
        if definition is None or not secrets.compare_digest(str(definition["sha256"]), sha256):
            raise ServerSetupRequestError("The selected definition version or checksum could not be verified.")
        try:
            decoded = json.loads(str(definition["definition_json"]))
            validate_egg_definition(decoded)
        except (ValueError, TypeError) as exc:
            raise ServerSetupRequestError("The stored definition no longer passes validation.") from exc

        previous_status = str(request["status"])
        now = _now()
        changed = connection.execute(
            """
            UPDATE customer_server_setup_requests
            SET definition_catalogue_id=?, definition_version_id=?, definition_sha256=?,
                status='ready_for_game_panel', updated_at=?
            WHERE request_id=? AND status=?
            """,
            (catalogue_id, version_id, sha256, now, request_id, previous_status),
        )
        if changed.rowcount != 1:
            raise ServerSetupRequestError(
                "This request was closed or changed; refresh the queue before linking a definition."
            )
        connection.execute(
            """
            INSERT INTO customer_server_setup_definition_audit
            (request_id, actor_user_id, action, catalogue_id, definition_version_id,
             definition_sha256, previous_status, new_status, created_at)
            VALUES (?, ?, 'definition_attached', ?, ?, ?, ?, 'ready_for_game_panel', ?)
            """,
            (request_id, actor_user_id, catalogue_id, version_id, sha256, previous_status, now),
        )
        updated = connection.execute(
            "SELECT * FROM customer_server_setup_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
    return {
        **_customer_view(updated),
        "owner_user_id": int(updated["owner_user_id"]),
        "internal_status": str(updated["status"]),
        "definition_catalogue_id": updated["definition_catalogue_id"],
        "definition_version_id": updated["definition_version_id"],
        "definition_sha256": updated["definition_sha256"],
        "admin_notes": str(updated["admin_notes"]),
        "verification_note": str(updated["verification_note"]),
    }


def update_admin_request(
    request_id: str,
    *,
    status: str,
    admin_notes: str | None = None,
    customer_message: str = "",
    verification_note: str | None = None,
    database_path=None,
) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{32}", request_id or ""):
        raise ServerSetupRequestError("That request could not be found.")
    if status not in ALL_STATUSES:
        raise ServerSetupRequestError("Choose a valid request status.")
    reply = _clean(customer_message, "details")
    _ensure_schema(database_path)
    now = _now()
    with _database(database_path or get_database_path()) as connection:
        row = connection.execute(
            "SELECT * FROM customer_server_setup_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise ServerSetupRequestError("That request could not be found.")
        if str(row["status"]) in TERMINAL_STATUSES and status not in TERMINAL_STATUSES:
            raise ServerSetupRequestError("Closed requests cannot be reopened; create a new request instead.")
        message_count = connection.execute(
            "SELECT COUNT(*) FROM customer_server_setup_messages WHERE request_id=?",
            (request_id,),
        ).fetchone()[0]
        if reply and int(message_count) >= MAX_MESSAGES_PER_REQUEST:
            raise ServerSetupRequestError("This request has reached its message limit.")
        notes = str(row["admin_notes"]) if admin_notes is None else _clean(admin_notes, "details")
        verification = (
            str(row["verification_note"])
            if verification_note is None
            else _clean(verification_note, "details")
        )
        if status == "available" and not verification:
            raise ServerSetupRequestError(
                "A fresh Game Panel verification note is required before marking this setup available."
            )
        connection.execute(
            """
            UPDATE customer_server_setup_requests
            SET status=?, admin_notes=?, verification_note=?, updated_at=?
            WHERE request_id=?
            """,
            (status, notes, verification, now, request_id),
        )
        if reply:
            connection.execute(
                """
                INSERT INTO customer_server_setup_messages
                (request_id, owner_user_id, sender_role, body, created_at)
                VALUES (?, ?, 'admin', ?, ?)
                """,
                (request_id, int(row["owner_user_id"]), reply, now),
            )
        updated = connection.execute(
            "SELECT * FROM customer_server_setup_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
    return {
        **_customer_view(updated),
        "owner_user_id": int(updated["owner_user_id"]),
        "internal_status": str(updated["status"]),
        "admin_notes": str(updated["admin_notes"]),
        "verification_note": str(updated["verification_note"]),
    }
