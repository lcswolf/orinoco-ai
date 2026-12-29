from __future__ import annotations

import sqlite3
import time
from datetime import UTC, datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from orinoco.db import create_user, initialise_database
from orinoco.host_worker.ca import HostWorkerCertificateAuthority
from orinoco.host_worker.csr import validate_worker_csr
from orinoco.host_worker.store import (
    complete_host_worker_enrolment,
    create_host_record,
    issue_host_worker_pairing_token,
    list_host_worker_records,
    record_authenticated_host_worker_heartbeat,
    revoke_host_worker_record,
    run_host_worker_test_centre_verification,
    start_host_worker_reboot_acceptance,
    verify_host_worker_reboot_acceptance,
)
from orinoco_host_worker.identity import prepare_worker_identity
from test_host_worker_enrolment_api import _install_fake_signer


def _paired_host(tmp_path, monkeypatch, *, service_state="active", timer_state="active", self_check="pass", worker_version="0.3.0", disposable_test=False):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("testcentreadmin", "a-long-admin-password-123", role="admin", database_path=database)
    owner = create_user("testcentreowner", "a-long-user-password-456", database_path=database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Test Centre node",
        created_by_user_id=admin.id,
        is_disposable_test=disposable_test,
        database_path=database,
    )
    token = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]),
        created_by_user_id=admin.id,
        ttl_seconds=300,
        database_path=database,
    )
    state_dir = tmp_path / "worker-state"
    identity = prepare_worker_identity(state_dir)
    _install_fake_signer(monkeypatch)
    authority = HostWorkerCertificateAuthority(tmp_path / "host-worker-ca")
    authority.initialize()
    issued = authority.issue_client_certificate(identity.csr_pem, expected_worker_id=identity.worker_id)
    certificate = x509.load_pem_x509_certificate(issued.certificate_pem)
    ca_certificate = x509.load_pem_x509_certificate(issued.ca_certificate_pem)
    csr_identity = validate_worker_csr(identity.csr_pem)
    complete_host_worker_enrolment(
        token=str(token["token"]),
        worker_id=identity.worker_id,
        serial_number=issued.serial_number,
        fingerprint_sha256=issued.fingerprint_sha256,
        ca_fingerprint_sha256=ca_certificate.fingerprint(hashes.SHA256()).hex(),
        csr_sha256=csr_identity.csr_sha256,
        certificate_pem=issued.certificate_pem.decode("ascii"),
        ca_certificate_pem=issued.ca_certificate_pem.decode("ascii"),
        issued_at=int(datetime.now(UTC).timestamp()),
        expires_at=int(certificate.not_valid_after_utc.timestamp()),
        database_path=database,
    )
    record_authenticated_host_worker_heartbeat(
        certificate_fingerprint_sha256=issued.fingerprint_sha256,
        worker_id=identity.worker_id,
        host_id=str(host["host_id"]),
        installation_id=str(token["installation_id"]),
        request_id="a" * 32,
        sequence=1,
        observed_at=int(time.time()),
        boot_id="11111111-1111-4111-8111-111111111111",
        worker_version=worker_version,
        service_state=service_state,
        timer_state=timer_state,
        self_check=self_check,
        database_path=database,
    )
    return database, admin, host, token, identity, issued


def test_test_centre_passes_fresh_healthy_authenticated_evidence(tmp_path, monkeypatch):
    database, admin, host, token, identity, issued = _paired_host(tmp_path, monkeypatch)
    result = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert result["status"] == "passed"
    assert result["verified"] is True
    assert len(result["checks"]) >= 10
    assert all(check["status"] == "passed" for check in result["checks"])
    records = list_host_worker_records(requested_by_user_id=admin.id, database_path=database)
    assert records[0]["status"] == "verified"
    assert records[0]["heartbeat_state"] == "fresh"
    assert records[0]["last_test_run_status"] == "passed"
    assert records[0]["last_test_run_completed_at"] == result["completed_at"]
    assert records[0]["last_test_run_id"] == result["run_id"]
    assert records[0]["last_test_run_correlation_id"] == result["correlation_id"]
    with sqlite3.connect(database) as connection:
        run = connection.execute(
            "SELECT status, correlation_id, results_json FROM host_worker_test_runs WHERE run_id=?",
            (result["run_id"],),
        ).fetchone()
    assert run[0] == "passed"
    assert run[1] == result["correlation_id"]
    assert "worker_version" in run[2]
    assert "private" not in run[2]


def test_test_centre_fails_if_worker_service_is_not_active(tmp_path, monkeypatch):
    database, admin, host, _, _, _ = _paired_host(tmp_path, monkeypatch, service_state="failed")
    result = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert result["status"] == "failed"
    assert result["verified"] is False
    failed = {check["check_id"] for check in result["checks"] if check["status"] == "failed"}
    assert "worker_service" in failed
    records = list_host_worker_records(requested_by_user_id=admin.id, database_path=database)
    assert records[0]["status"] == "paired"


def test_test_centre_fails_on_version_mismatch_and_demotes_previous_verification(tmp_path, monkeypatch):
    database, admin, host, _, _, _ = _paired_host(tmp_path, monkeypatch)
    passed = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert passed["verified"] is True
    failed = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.2.0",
        database_path=database,
    )
    assert failed["status"] == "failed"
    assert "worker_version" in {check["check_id"] for check in failed["checks"] if check["status"] == "failed"}
    records = list_host_worker_records(requested_by_user_id=admin.id, database_path=database)
    assert records[0]["status"] == "paired"


def test_test_centre_fails_stale_heartbeat_and_revoked_host_stays_revoked(tmp_path, monkeypatch):
    database, admin, host, _, _, _ = _paired_host(tmp_path, monkeypatch)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE host_worker_hosts SET last_heartbeat_received_at=? WHERE host_id=?",
            (datetime.fromtimestamp(time.time() - 301, UTC).isoformat(), host["host_id"]),
        )
    stale_records = list_host_worker_records(requested_by_user_id=admin.id, database_path=database)
    assert stale_records[0]["heartbeat_state"] == "stale"
    stale = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert stale["status"] == "failed"
    assert "heartbeat_freshness" in {check["check_id"] for check in stale["checks"] if check["status"] == "failed"}
    revoke_host_worker_record(host_id=str(host["host_id"]), revoked_by_user_id=admin.id, database_path=database)
    revoked = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert revoked["status"] == "failed"
    records = list_host_worker_records(requested_by_user_id=admin.id, database_path=database)
    assert records[0]["status"] == "revoked"
    assert records[0]["heartbeat_state"] == "unavailable"


def test_test_centre_rejects_non_admin_and_invalid_host(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    user = create_user("testcentreuser", "a-long-user-password-123", database_path=database)
    admin = create_user("testcentreadmin", "a-long-admin-password-123", role="admin", database_path=database)
    import pytest
    with pytest.raises(PermissionError):
        run_host_worker_test_centre_verification(
            host_id="00000000-0000-0000-0000-000000000001",
            requested_by_user_id=user.id,
            expected_worker_version="0.3.0",
            database_path=database,
        )
    with pytest.raises(ValueError):
        run_host_worker_test_centre_verification(
            host_id="not-a-uuid",
            requested_by_user_id=admin.id,
            expected_worker_version="0.3.0",
            database_path=database,
        )



def test_test_centre_requires_active_timer_and_passing_self_check(tmp_path, monkeypatch):
    database, admin, host, _, _, _ = _paired_host(tmp_path, monkeypatch, timer_state="inactive", self_check="fail")
    result = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    failed = {check["check_id"] for check in result["checks"] if check["status"] == "failed"}
    assert result["status"] == "failed"
    assert {"worker_timer", "worker_self_check"} <= failed


def _send_test_heartbeat(database, host, token, identity, issued, *, sequence, boot_id, service_state="active", timer_state="active", self_check="pass"):
    return record_authenticated_host_worker_heartbeat(
        certificate_fingerprint_sha256=issued.fingerprint_sha256,
        worker_id=identity.worker_id,
        host_id=str(host["host_id"]),
        installation_id=str(token["installation_id"]),
        request_id=f"{sequence:032x}",
        sequence=sequence,
        observed_at=int(time.time()),
        boot_id=boot_id,
        worker_version="0.3.0",
        service_state=service_state,
        timer_state=timer_state,
        self_check=self_check,
        database_path=database,
    )


def test_reboot_acceptance_requires_explicit_disposable_host(tmp_path, monkeypatch):
    import pytest
    from orinoco.host_worker.store import HostWorkerStoreError

    database, admin, host, _, _, _ = _paired_host(tmp_path, monkeypatch, disposable_test=False)
    with pytest.raises(HostWorkerStoreError, match="disposable test hosts"):
        start_host_worker_reboot_acceptance(
            host_id=str(host["host_id"]),
            requested_by_user_id=admin.id,
            expected_worker_version="0.3.0",
            database_path=database,
        )


def test_reboot_acceptance_waits_for_new_boot_and_then_passes(tmp_path, monkeypatch):
    database, admin, host, token, identity, issued = _paired_host(
        tmp_path, monkeypatch, disposable_test=True
    )
    started = start_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert started["status"] == "pending"
    assert "Orinoco will not reboot it" in started["instructions"]

    waiting = verify_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert waiting["status"] == "waiting_for_heartbeat"

    _send_test_heartbeat(
        database, host, token, identity, issued,
        sequence=2,
        boot_id="11111111-1111-4111-8111-111111111111",
    )
    not_rebooted = verify_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert not_rebooted["status"] == "waiting_for_reboot"

    _send_test_heartbeat(
        database, host, token, identity, issued,
        sequence=3,
        boot_id="22222222-2222-4222-8222-222222222222",
    )
    passed = verify_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert passed["status"] == "passed"
    assert passed["verified"] is True
    assert {check["id"] for check in passed["checks"]} == {
        "worker_version_current", "boot_identity_changed", "worker_service_active",
        "worker_timer_active", "worker_self_check"
    }
    with sqlite3.connect(database) as connection:
        events = connection.execute(
            "SELECT event_type FROM host_worker_reboot_test_events WHERE test_id=? ORDER BY event_id",
            (started["test_id"],),
        ).fetchall()
        assert events == [("started",), ("passed",)]
        import pytest
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE host_worker_reboot_test_events SET event_type='failed' WHERE test_id=?",
                (started["test_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM host_worker_reboot_test_events WHERE test_id=?",
                (started["test_id"],),
            )


def test_reboot_acceptance_fails_when_worker_does_not_recover_after_reboot(tmp_path, monkeypatch):
    database, admin, host, token, identity, issued = _paired_host(
        tmp_path, monkeypatch, disposable_test=True
    )
    start_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    _send_test_heartbeat(
        database, host, token, identity, issued,
        sequence=2,
        boot_id="33333333-3333-4333-8333-333333333333",
        service_state="failed",
    )
    failed = verify_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert failed["status"] == "failed"
    assert failed["verified"] is False
    assert "worker_service_active" in {check["id"] for check in failed["checks"] if check["status"] == "failed"}


def test_reboot_acceptance_expires_and_prevents_parallel_pending_runs(tmp_path, monkeypatch):
    import pytest
    from orinoco.host_worker.store import HostWorkerStoreError

    database, admin, host, _, _, _ = _paired_host(tmp_path, monkeypatch, disposable_test=True)
    started = start_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    with pytest.raises(HostWorkerStoreError, match="already pending"):
        start_host_worker_reboot_acceptance(
            host_id=str(host["host_id"]),
            requested_by_user_id=admin.id,
            expected_worker_version="0.3.0",
            database_path=database,
        )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE host_worker_reboot_tests SET expires_at=? WHERE test_id=?",
            (int(time.time()) - 1, started["test_id"]),
        )
    expired = verify_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert expired["status"] == "expired"



def test_test_centre_does_not_verify_legacy_worker_without_boot_identity(tmp_path, monkeypatch):
    database, admin, host, _, _, _ = _paired_host(tmp_path, monkeypatch)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE host_worker_hosts SET last_heartbeat_boot_id=NULL WHERE host_id=?",
            (host["host_id"],),
        )
    result = run_host_worker_test_centre_verification(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    assert result["status"] == "failed"
    failed = {check["check_id"] for check in result["checks"] if check["status"] == "failed"}
    assert "heartbeat_boot_identity" in failed



def test_reboot_acceptance_is_closed_if_host_is_revoked(tmp_path, monkeypatch):
    database, admin, host, _, _, _ = _paired_host(
        tmp_path, monkeypatch, disposable_test=True
    )
    start_host_worker_reboot_acceptance(
        host_id=str(host["host_id"]),
        requested_by_user_id=admin.id,
        expected_worker_version="0.3.0",
        database_path=database,
    )
    revoke_host_worker_record(
        host_id=str(host["host_id"]),
        revoked_by_user_id=admin.id,
        database_path=database,
    )
    import pytest
    with pytest.raises(LookupError, match="No pending reboot acceptance"):
        verify_host_worker_reboot_acceptance(
            host_id=str(host["host_id"]),
            requested_by_user_id=admin.id,
            expected_worker_version="0.3.0",
            database_path=database,
        )
    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM host_worker_reboot_tests WHERE host_id=?",
            (host["host_id"],),
        ).fetchone()[0]
        event = connection.execute(
            "SELECT event_type FROM host_worker_reboot_test_events WHERE host_id=? ORDER BY event_id DESC LIMIT 1",
            (host["host_id"],),
        ).fetchone()[0]
    assert status == "failed"
    assert event == "failed"



def test_reboot_acceptance_requires_current_worker_release(tmp_path, monkeypatch):
    import pytest
    from orinoco.host_worker.store import HostWorkerStoreError

    database, admin, host, _, _, _ = _paired_host(
        tmp_path, monkeypatch, disposable_test=True, worker_version="0.2.0"
    )
    with pytest.raises(HostWorkerStoreError, match="current supported version"):
        start_host_worker_reboot_acceptance(
            host_id=str(host["host_id"]),
            requested_by_user_id=admin.id,
            expected_worker_version="0.3.0",
            database_path=database,
        )
