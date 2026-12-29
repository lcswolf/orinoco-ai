from __future__ import annotations

import hashlib
import sqlite3
import time
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID

from orinoco.db import create_user, initialise_database
from orinoco.host_worker.ca import HostWorkerCertificateAuthority
from orinoco.host_worker import ca as ca_module
from orinoco.host_worker.csr import validate_worker_csr
from orinoco.host_worker.store import (
    complete_host_worker_enrolment,
    create_host_record,
    issue_host_worker_pairing_token,
    record_authenticated_host_worker_heartbeat,
    revoke_host_worker_record,
)
from orinoco.main import app
from test_host_worker_enrolment_api import _install_fake_signer


def _paired_host(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("heartbeatadmin", "a-long-admin-password-123", role="admin", database_path=database)
    owner = create_user("heartbeatowner", "a-long-user-password-456", database_path=database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Heartbeat acceptance node",
        created_by_user_id=admin.id,
        database_path=database,
    )
    token = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]),
        created_by_user_id=admin.id,
        ttl_seconds=300,
        database_path=database,
    )
    key = Ed25519PrivateKey.generate()
    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    worker_id = hashlib.sha256(public_der).hexdigest()[:32]
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, worker_id)]))
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:orinoco:worker:{worker_id}")]),
            critical=False,
        )
        .sign(key, algorithm=None)
    )
    csr_pem = csr.public_bytes(serialization.Encoding.PEM)
    identity = validate_worker_csr(csr_pem)
    _install_fake_signer(monkeypatch)
    ca = HostWorkerCertificateAuthority(tmp_path / "host-worker-ca")
    issued = ca.issue_client_certificate(csr_pem, expected_worker_id=worker_id)
    ca_cert = x509.load_pem_x509_certificate(issued.ca_certificate_pem)
    cert = x509.load_pem_x509_certificate(issued.certificate_pem)
    complete_host_worker_enrolment(
        token=str(token["token"]),
        worker_id=worker_id,
        serial_number=issued.serial_number,
        fingerprint_sha256=issued.fingerprint_sha256,
        ca_fingerprint_sha256=ca_cert.fingerprint(hashes.SHA256()).hex(),
        csr_sha256=identity.csr_sha256,
        certificate_pem=issued.certificate_pem.decode("ascii"),
        ca_certificate_pem=issued.ca_certificate_pem.decode("ascii"),
        issued_at=int(datetime.now(UTC).timestamp()),
        expires_at=int(cert.not_valid_after_utc.timestamp()),
        database_path=database,
    )
    return database, admin, host, token, worker_id, issued


def _heartbeat_payload(host, token, worker_id, sequence=1, request_id="a" * 32):
    return {
        "protocol_version": 1,
        "host_id": host["host_id"],
        "installation_id": token["installation_id"],
        "worker_id": worker_id,
        "request_id": request_id,
        "sequence": sequence,
        "observed_at": int(time.time()),
        "boot_id": "11111111-1111-4111-8111-111111111111",
        "worker_version": "0.1.0",
        "service_state": "active",
        "timer_state": "active",
        "self_check": "pass",
    }


def _headers(worker_id, issued):
    return {
        "X-Orinoco-Worker-Client-Verify": "SUCCESS",
        "X-Orinoco-Worker-Cert-Fingerprint": issued.fingerprint_sha256,
        "X-Orinoco-Worker-Cert-URI": f"urn:orinoco:worker:{worker_id}",
    }


def test_authenticated_heartbeat_records_evidence_but_does_not_mark_verified(tmp_path, monkeypatch):
    database, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    with TestClient(app, base_url="https://worker.example.test", client=("127.0.0.1", 8443)) as client:
        response = client.post(
            "/api/host-worker/v1/heartbeat",
            json=_heartbeat_payload(host, token, worker_id),
            headers=_headers(worker_id, issued),
        )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "paired"
    assert result["sequence"] == 1
    assert result["self_check"] == "pass"
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT status, last_heartbeat_sequence, last_heartbeat_received_at "
            "FROM host_worker_hosts WHERE host_id=?", (host["host_id"],)
        ).fetchone()
    assert row[0] == "paired"  # Heartbeat is not Test Centre verification.
    assert row[1] == 1
    assert row[2]


def test_heartbeat_rejects_replay_and_non_monotonic_sequence(tmp_path, monkeypatch):
    _, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    with TestClient(app, base_url="https://worker.example.test", client=("127.0.0.1", 8443)) as client:
        first = client.post("/api/host-worker/v1/heartbeat", json=_heartbeat_payload(host, token, worker_id), headers=_headers(worker_id, issued))
        duplicate_id = client.post("/api/host-worker/v1/heartbeat", json=_heartbeat_payload(host, token, worker_id, sequence=2), headers=_headers(worker_id, issued))
        stale_sequence = client.post("/api/host-worker/v1/heartbeat", json=_heartbeat_payload(host, token, worker_id, sequence=1, request_id="b" * 32), headers=_headers(worker_id, issued))
    assert first.status_code == 200
    assert duplicate_id.status_code == 409
    assert stale_sequence.status_code == 409


def test_heartbeat_rejects_untrusted_proxy_even_with_spoofed_mtls_headers(tmp_path, monkeypatch):
    _, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    with TestClient(app, base_url="https://worker.example.test", client=("192.0.2.25", 8443)) as client:
        response = client.post(
            "/api/host-worker/v1/heartbeat",
            json=_heartbeat_payload(host, token, worker_id),
            headers=_headers(worker_id, issued),
        )
    assert response.status_code == 403


def test_heartbeat_rejects_wrong_certificate_uri_and_unverified_client(tmp_path, monkeypatch):
    _, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    headers = _headers(worker_id, issued)
    headers["X-Orinoco-Worker-Cert-URI"] = "urn:orinoco:worker:" + ("0" * 32)
    with TestClient(app, base_url="https://worker.example.test", client=("127.0.0.1", 8443)) as client:
        wrong_identity = client.post("/api/host-worker/v1/heartbeat", json=_heartbeat_payload(host, token, worker_id), headers=headers)
        headers = _headers(worker_id, issued)
        headers["X-Orinoco-Worker-Client-Verify"] = "FAILED"
        unverified = client.post("/api/host-worker/v1/heartbeat", json=_heartbeat_payload(host, token, worker_id), headers=headers)
    assert wrong_identity.status_code == 401
    assert unverified.status_code == 401


def test_heartbeat_rejects_revoked_host_and_expired_or_invalid_payload(tmp_path, monkeypatch):
    database, admin, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    revoke_host_worker_record(host_id=str(host["host_id"]), revoked_by_user_id=admin.id, database_path=database)
    with TestClient(app, base_url="https://worker.example.test", client=("127.0.0.1", 8443)) as client:
        revoked = client.post("/api/host-worker/v1/heartbeat", json=_heartbeat_payload(host, token, worker_id), headers=_headers(worker_id, issued))
        extra = client.post("/api/host-worker/v1/heartbeat", json={**_heartbeat_payload(host, token, worker_id, request_id="c" * 32), "shell": "id"}, headers=_headers(worker_id, issued))
    assert revoked.status_code == 409
    assert extra.status_code == 422


def test_heartbeat_store_rejects_old_observation_time_and_duplicate_request_id(tmp_path, monkeypatch):
    database, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    import pytest
    from orinoco.host_worker.store import HostWorkerStoreError

    kwargs = {
        "certificate_fingerprint_sha256": issued.fingerprint_sha256,
        "worker_id": worker_id,
        "host_id": str(host["host_id"]),
        "installation_id": str(token["installation_id"]),
        "request_id": "d" * 32,
        "sequence": 1,
        "observed_at": int(time.time()) - 301,
        "boot_id": "11111111-1111-4111-8111-111111111111",
        "worker_version": "0.1.0",
        "service_state": "active",
        "timer_state": "active",
        "self_check": "pass",
        "database_path": database,
    }
    with pytest.raises(ValueError):
        record_authenticated_host_worker_heartbeat(**kwargs)
    kwargs["observed_at"] = int(time.time())
    record_authenticated_host_worker_heartbeat(**kwargs)
    kwargs["sequence"] = 2
    with pytest.raises(HostWorkerStoreError):
        record_authenticated_host_worker_heartbeat(**kwargs)



def test_verified_host_continues_receiving_authenticated_heartbeats(tmp_path, monkeypatch):
    database, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE host_worker_hosts SET status='verified', verified_at=? WHERE host_id=?",
            (datetime.now(UTC).isoformat(), host["host_id"]),
        )
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    with TestClient(app, base_url="https://worker.example.test", client=("127.0.0.1", 8443)) as client:
        response = client.post(
            "/api/host-worker/v1/heartbeat",
            json=_heartbeat_payload(host, token, worker_id),
            headers=_headers(worker_id, issued),
        )
    assert response.status_code == 200
    assert response.json()["status"] == "verified"
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT status, last_heartbeat_sequence FROM host_worker_hosts WHERE host_id=?",
            (host["host_id"],),
        ).fetchone()
    assert row == ("verified", 1)



def test_legacy_worker_heartbeat_without_boot_id_remains_paired_but_not_reboot_ready(tmp_path, monkeypatch):
    database, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    payload = _heartbeat_payload(host, token, worker_id)
    payload.pop("boot_id")
    with TestClient(app, base_url="https://worker.example.test", client=("127.0.0.1", 8443)) as client:
        response = client.post(
            "/api/host-worker/v1/heartbeat",
            json=payload,
            headers=_headers(worker_id, issued),
        )
    assert response.status_code == 200
    assert response.json()["status"] == "paired"
    with sqlite3.connect(database) as connection:
        boot_id = connection.execute(
            "SELECT last_heartbeat_boot_id FROM host_worker_hosts WHERE host_id=?",
            (host["host_id"],),
        ).fetchone()[0]
    assert boot_id is None

def test_authenticated_heartbeat_rejects_certificate_revoked_in_signer_crl(tmp_path, monkeypatch):
    database, _, host, token, worker_id, issued = _paired_host(tmp_path, monkeypatch)
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    signer = ca_module.HostWorkerSignerClient()
    signer.revoke_worker_certificate(issued.serial_number)
    with TestClient(app, base_url="https://worker.example.test", client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/host-worker/v1/heartbeat",
            headers=_headers(worker_id, issued),
            json=_heartbeat_payload(host, token, worker_id),
        )
    assert response.status_code == 401
    assert "revoked by the signer" in response.json()["detail"]
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT last_heartbeat_sequence FROM host_worker_hosts WHERE host_id=?",
            (host["host_id"],),
        ).fetchone()[0] == 0
