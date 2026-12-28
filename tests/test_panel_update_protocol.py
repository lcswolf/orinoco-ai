"""Security tests for the restricted Panel maintenance job protocol."""
from __future__ import annotations

from dataclasses import replace

import pytest

from orinoco.panel_updates.protocol import (
    JobValidationError,
    ReplayGuard,
    sign_job,
    validate_job,
)


SECRET = b"test-only-agent-secret-material-at-least-32-bytes"
NOW = 1_800_000_000


def make_job(**overrides):
    values = {
        "job_id": "job-001",
        "agent_id": "panel-host-01",
        "target_id": "panel-primary",
        "operation": "panel.inspect",
        "issued_at": NOW,
        "expires_at": NOW + 120,
        "nonce": "nonce-001",
        "payload": {},
        "secret": SECRET,
    }
    values.update(overrides)
    return sign_job(**values)


def test_valid_job_is_accepted_once(tmp_path):
    guard = ReplayGuard(tmp_path / "replay.sqlite3")
    job = make_job()
    validate_job(job, expected_agent_id="panel-host-01", secret=SECRET, replay_guard=guard, now=NOW)
    with pytest.raises(JobValidationError, match="already been used"):
        validate_job(job, expected_agent_id="panel-host-01", secret=SECRET, replay_guard=guard, now=NOW)


def test_replay_guard_survives_restart(tmp_path):
    path = tmp_path / "replay.sqlite3"
    job = make_job()
    validate_job(job, expected_agent_id="panel-host-01", secret=SECRET,
                 replay_guard=ReplayGuard(path), now=NOW)
    with pytest.raises(JobValidationError, match="already been used"):
        validate_job(job, expected_agent_id="panel-host-01", secret=SECRET,
                     replay_guard=ReplayGuard(path), now=NOW)


@pytest.mark.parametrize("operation", ["shell.exec", "panel.migrate", "../backup", "wings.update", "wings.restart"])
def test_unknown_or_mutating_operation_is_rejected(operation, tmp_path):
    job = make_job(operation=operation)
    with pytest.raises(JobValidationError, match="not allowlisted"):
        validate_job(job, expected_agent_id="panel-host-01", secret=SECRET,
                     replay_guard=ReplayGuard(tmp_path / "replay.sqlite3"), now=NOW)


def test_job_for_another_agent_is_rejected(tmp_path):
    job = make_job()
    with pytest.raises(JobValidationError, match="different agent"):
        validate_job(job, expected_agent_id="wings-node-02", secret=SECRET,
                     replay_guard=ReplayGuard(tmp_path / "replay.sqlite3"), now=NOW)


def test_payload_cannot_smuggle_commands_or_paths(tmp_path):
    job = make_job(payload={"command": "rm -rf /", "path": "/etc"})
    with pytest.raises(JobValidationError, match="does not accept operation arguments"):
        validate_job(job, expected_agent_id="panel-host-01", secret=SECRET,
                     replay_guard=ReplayGuard(tmp_path / "replay.sqlite3"), now=NOW)


def test_expired_job_is_rejected(tmp_path):
    job = make_job(expires_at=NOW)
    with pytest.raises(JobValidationError, match="expired"):
        validate_job(job, expected_agent_id="panel-host-01", secret=SECRET,
                     replay_guard=ReplayGuard(tmp_path / "replay.sqlite3"), now=NOW)


def test_tampered_signature_is_rejected(tmp_path):
    job = make_job()
    tampered = replace(job, target_id="panel-secondary")
    with pytest.raises(JobValidationError, match="signature"):
        validate_job(tampered, expected_agent_id="panel-host-01", secret=SECRET,
                     replay_guard=ReplayGuard(tmp_path / "replay.sqlite3"), now=NOW)


def test_short_secret_is_rejected(tmp_path):
    job = make_job()
    with pytest.raises(JobValidationError, match="too short"):
        validate_job(job, expected_agent_id="panel-host-01", secret=b"short",
                     replay_guard=ReplayGuard(tmp_path / "replay.sqlite3"), now=NOW)
