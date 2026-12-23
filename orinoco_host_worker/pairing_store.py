"""Durable SQLite primitives for single-use Host Worker enrolment and replay state.

The database must live in a root-owned directory accessible only to the Orinoco
service account. These primitives do not authorise staff, issue certificates,
provide mutual TLS, or dispatch worker operations.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .protocol import PROTOCOL_VERSION, verify_pairing_token


class PairingStoreError(RuntimeError):
    """Pairing state could not be safely persisted."""


class SQLitePairingStore:
    """Atomic, single-use enrolment and monotonic request state.

    Each operation uses BEGIN IMMEDIATE so concurrent callers cannot both
    consume one enrolment token or claim the same sequence/request ID.
    """

    def __init__(self, database_path: Path):
        self.database_path = Path(database_path)
        if not self.database_path.is_absolute():
            raise ValueError("Pairing database path must be absolute.")
        if self.database_path.is_symlink():
            raise PairingStoreError("Pairing database must not be a symlink.")
        # Reject symlinks in every existing ancestor before mkdir can follow one.
        # Checking only the immediate parent would still allow an indirect path
        # such as /safe/link/private/pairing.sqlite3 to escape the intended root.
        for ancestor in reversed(self.database_path.parents):
            try:
                ancestor_stat = ancestor.lstat()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise PairingStoreError("Pairing database path cannot be inspected safely.") from exc
            if ancestor.is_symlink() or not ancestor.is_dir():
                raise PairingStoreError("Pairing database path must use a real directory at every level.")
        self.database_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            parent_stat = self.database_path.parent.lstat()
        except OSError as exc:
            raise PairingStoreError("Pairing database directory cannot be inspected safely.") from exc
        if self.database_path.parent.is_symlink() or not self.database_path.parent.is_dir():
            raise PairingStoreError("Pairing database directory must be a real directory.")
        if parent_stat.st_mode & 0o077:
            raise PairingStoreError(
                "Pairing database directory must not be accessible by group or other users."
            )
        self._initialise()

    def _connect(self) -> sqlite3.Connection:
        if self.database_path.is_symlink():
            raise PairingStoreError("Pairing database must not be a symlink.")
        connection = sqlite3.connect(self.database_path, timeout=5, isolation_level=None)
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            os.chmod(self.database_path, 0o600)
        except OSError:
            connection.close()
            raise
        return connection

    def _initialise(self) -> None:
        connection = self._connect()
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS enrolments (
                    token_verifier TEXT PRIMARY KEY,
                    worker_id TEXT NOT NULL,
                    installation_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    host_id TEXT NOT NULL,
                    protocol_version INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    consumed_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS worker_sequences (
                    worker_id TEXT PRIMARY KEY,
                    last_sequence INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS seen_requests (
                    worker_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    accepted_at INTEGER NOT NULL,
                    PRIMARY KEY (worker_id, request_id),
                    UNIQUE (worker_id, sequence)
                );
            """)
        finally:
            connection.close()

    def register_enrolment(
        self, *, token_verifier: str, worker_id: str, installation_id: str,
        tenant_id: str, host_id: str, expires_at: int,
    ) -> None:
        if (not isinstance(token_verifier, str) or len(token_verifier) != 64 or
            any(ch not in "0123456789abcdef" for ch in token_verifier)):
            raise ValueError("Token verifier must be a SHA-256 hex digest.")
        values = (worker_id, installation_id, tenant_id, host_id)
        if any(
            not isinstance(value, str) or not value or len(value) > 128 or not value.isascii()
            for value in values
        ):
            raise ValueError("Enrolment identity fields must be non-empty strings of at most 128 characters.")
        if isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at <= 0:
            raise ValueError("Enrolment expiry must be a positive integer.")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO enrolments
                (token_verifier, worker_id, installation_id, tenant_id, host_id, protocol_version, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (token_verifier, worker_id, installation_id, tenant_id, host_id, PROTOCOL_VERSION, expires_at),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def consume_enrolment(
        self, *, token: str, worker_id: str, installation_id: str,
        tenant_id: str, host_id: str, now: int,
    ) -> bool:
        if isinstance(now, bool) or not isinstance(now, int) or now < 0:
            return False
        if not isinstance(token, str) or not token or len(token) > 128 or not token.isascii():
            return False
        identities = (worker_id, installation_id, tenant_id, host_id)
        if any(
            not isinstance(value, str) or not value or len(value) > 128 or not value.isascii()
            for value in identities
        ):
            return False
        import hashlib
        verifier = hashlib.sha256(token.encode("utf-8")).hexdigest()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT token_verifier, protocol_version, expires_at, consumed_at
                FROM enrolments WHERE token_verifier=? AND worker_id=? AND installation_id=?
                AND tenant_id=? AND host_id=?""",
                (verifier, worker_id, installation_id, tenant_id, host_id),
            ).fetchone()
            if row is None:
                connection.rollback()
                return False
            stored_verifier, version, expires_at, consumed_at = row
            if (not verify_pairing_token(token, stored_verifier)
                or version != PROTOCOL_VERSION or expires_at <= now or consumed_at is not None):
                connection.rollback()
                return False
            changed = connection.execute(
                "UPDATE enrolments SET consumed_at=? WHERE token_verifier=? AND consumed_at IS NULL",
                (now, verifier),
            ).rowcount
            if changed != 1:
                connection.rollback()
                return False
            connection.commit()
            return True
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def claim_request(self, *, worker_id: str, request_id: str, sequence: int, now: int) -> bool:
        """Atomically accept exactly the next sequence and a never-seen request ID."""
        if (
            not isinstance(worker_id, str) or not worker_id
            or len(worker_id) > 128 or not worker_id.isascii()
        ):
            return False
        if (not isinstance(request_id, str) or len(request_id) != 32
            or any(ch not in "0123456789abcdef" for ch in request_id)):
            return False
        if (isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1
            or isinstance(now, bool) or not isinstance(now, int) or now < 0):
            return False
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT last_sequence FROM worker_sequences WHERE worker_id=?", (worker_id,)
            ).fetchone()
            previous = row[0] if row else 0
            if sequence != previous + 1:
                connection.rollback()
                return False
            connection.execute(
                "INSERT INTO seen_requests(worker_id, request_id, sequence, accepted_at) VALUES (?, ?, ?, ?)",
                (worker_id, request_id, sequence, now),
            )
            connection.execute(
                """INSERT INTO worker_sequences(worker_id, last_sequence) VALUES (?, ?)
                ON CONFLICT(worker_id) DO UPDATE SET last_sequence=excluded.last_sequence""",
                (worker_id, sequence),
            )
            connection.commit()
            return True
        except sqlite3.IntegrityError:
            connection.rollback()
            return False
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
