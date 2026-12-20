"""Authenticated, replay-resistant job envelopes for the Panel maintenance agent.

This module validates intent only. It does not execute commands or grant the
Orinoco application container access to host resources.
"""
from __future__ import annotations

import hashlib
from contextlib import closing
import hmac
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final


class JobValidationError(ValueError):
    """Raised when a maintenance job is malformed or unauthorised."""


ALLOWED_OPERATIONS: Final[frozenset[str]] = frozenset({
    "agent.health",
    "panel.inspect",
    "panel.preflight",
    "panel.backup.create",
    "panel.backup.verify",
    "panel.restore.inventory",
    "wings.inspect",
    "wings.restart",
})
_IDENTIFIER = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
MAX_TTL_SECONDS: Final[int] = 300
MAX_CLOCK_SKEW_SECONDS: Final[int] = 30


@dataclass(frozen=True, slots=True)
class MaintenanceJob:
    """A fixed-operation request; arbitrary command or path arguments are absent."""

    job_id: str
    agent_id: str
    target_id: str
    operation: str
    issued_at: int
    expires_at: int
    nonce: str
    payload: dict[str, object]
    signature: str


def _canonical(job: MaintenanceJob) -> bytes:
    unsigned = {
        "agent_id": job.agent_id,
        "expires_at": job.expires_at,
        "issued_at": job.issued_at,
        "job_id": job.job_id,
        "nonce": job.nonce,
        "operation": job.operation,
        "payload": job.payload,
        "target_id": job.target_id,
    }
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sign_job(
    *, job_id: str, agent_id: str, target_id: str, operation: str,
    issued_at: int, expires_at: int, nonce: str,
    payload: dict[str, object], secret: bytes,
) -> MaintenanceJob:
    """Build a signed job envelope for trusted Orinoco-side dispatch code."""
    unsigned = MaintenanceJob(
        job_id, agent_id, target_id, operation, issued_at, expires_at,
        nonce, payload, "",
    )
    signature = hmac.new(secret, _canonical(unsigned), hashlib.sha256).hexdigest()
    return MaintenanceJob(
        job_id, agent_id, target_id, operation, issued_at, expires_at,
        nonce, payload, signature,
    )


class ReplayGuard:
    """Durable one-time job/nonce ledger backed by SQLite uniqueness constraints."""

    def __init__(self, database: Path | str) -> None:
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS maintenance_job_replays (
                    job_id TEXT PRIMARY KEY,
                    nonce TEXT NOT NULL UNIQUE,
                    accepted_at INTEGER NOT NULL
                )"""
            )
            connection.commit()
        try:
            self.database.chmod(0o600)
        except OSError:
            pass

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10)
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def consume(self, job: MaintenanceJob, *, now: int | None = None) -> None:
        """Atomically consume an authenticated job ID and nonce exactly once."""
        accepted_at = int(time.time()) if now is None else now
        try:
            with closing(self._connect()) as connection:
                with connection:
                    connection.execute(
                        "INSERT INTO maintenance_job_replays(job_id, nonce, accepted_at) VALUES (?, ?, ?)",
                        (job.job_id, job.nonce, accepted_at),
                    )
        except sqlite3.IntegrityError as exc:
            raise JobValidationError("Job or nonce has already been used.") from exc


def validate_job(
    job: MaintenanceJob, *, expected_agent_id: str, secret: bytes,
    replay_guard: ReplayGuard, now: int | None = None,
) -> None:
    """Validate identity, allowlist, empty argument contract, time and signature.

    The replay ledger is updated only after every other validation succeeds.
    """
    current = int(time.time()) if now is None else now
    if len(secret) < 32:
        raise JobValidationError("Agent authentication key is too short.")
    for name, value in (
        ("job_id", job.job_id), ("agent_id", job.agent_id),
        ("target_id", job.target_id), ("nonce", job.nonce),
    ):
        if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
            raise JobValidationError(f"Invalid {name}.")
    if job.agent_id != expected_agent_id:
        raise JobValidationError("Job is addressed to a different agent.")
    if job.operation not in ALLOWED_OPERATIONS:
        raise JobValidationError("Operation is not allowlisted.")
    if job.payload != {}:
        raise JobValidationError("This protocol version does not accept operation arguments.")
    if not isinstance(job.issued_at, int) or not isinstance(job.expires_at, int):
        raise JobValidationError("Invalid job timestamps.")
    if job.issued_at > current + MAX_CLOCK_SKEW_SECONDS:
        raise JobValidationError("Job issue time is in the future.")
    if job.expires_at <= current or job.expires_at <= job.issued_at:
        raise JobValidationError("Job has expired or has an invalid expiry.")
    if job.expires_at - job.issued_at > MAX_TTL_SECONDS:
        raise JobValidationError("Job lifetime exceeds the permitted maximum.")
    if not isinstance(job.signature, str) or not re.fullmatch(r"[0-9a-f]{64}", job.signature):
        raise JobValidationError("Invalid job signature.")
    expected = hmac.new(secret, _canonical(job), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, job.signature):
        raise JobValidationError("Job signature verification failed.")
    replay_guard.consume(job, now=current)
