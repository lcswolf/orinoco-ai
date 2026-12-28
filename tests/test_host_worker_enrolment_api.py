from __future__ import annotations

import hashlib
import sqlite3
from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from orinoco.db import create_user, initialise_database
from orinoco.host_worker.ca import HostWorkerCertificateAuthority
from orinoco.host_worker.store import create_host_record, issue_host_worker_pairing_token
from orinoco.main import app


def _csr():
    key = Ed25519PrivateKey.generate()
    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    worker_id = hashlib.sha256(public_der).hexdigest()[:32]
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, worker_id)]))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.UniformResourceIdentifier(f"urn:orinoco:worker:{worker_id}")
            ]),
            critical=False,
        )
        .sign(key, algorithm=None)
    )
    return worker_id, request.public_bytes(serialization.Encoding.PEM)


def _setup(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "127.0.0.1")
    initialise_database(database)
    admin = create_user("enroladmin", "a-long-admin-password-123", role="admin", database_path=database)
    owner = create_user("enrolowner", "a-long-user-password-456", database_path=database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Disposable test node",
        created_by_user_id=admin.id,
        database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]),
        created_by_user_id=admin.id,
        ttl_seconds=300,
        database_path=database,
    )
    return database, host, issued


def test_public_enrolment_redeems_token_and_returns_only_public_certificate_material(tmp_path, monkeypatch):
    database, host, issued = _setup(tmp_path, monkeypatch)
    authority = HostWorkerCertificateAuthority(tmp_path / "host-worker-ca")
    authority.initialize()
    worker_id, csr_pem = _csr()

    with TestClient(app, base_url="https://testserver", headers={"X-Forwarded-Proto": "https"}, client=("127.0.0.1", 8443)) as client:
        response = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": issued["token"], "csr_pem": csr_pem.decode("ascii")},
        )
        repeated = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": issued["token"], "csr_pem": csr_pem.decode("ascii")},
        )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store, private"
    assert response.headers["referrer-policy"] == "no-referrer"
    payload = response.json()
    assert payload["host_id"] == host["host_id"]
    assert payload["installation_id"] == issued["installation_id"]
    assert payload["worker_id"] == worker_id
    assert payload["protocol_version"] == 1
    assert "BEGIN CERTIFICATE" in payload["certificate_pem"]
    assert "BEGIN CERTIFICATE" in payload["ca_certificate_pem"]
    assert "PRIVATE KEY" not in payload["certificate_pem"]
    assert "PRIVATE KEY" not in payload["ca_certificate_pem"]
    assert repeated.status_code == 200
    repeated_payload = repeated.json()
    assert repeated_payload["serial_number"] == payload["serial_number"]
    assert repeated_payload["certificate_pem"] == payload["certificate_pem"]
    assert repeated_payload["ca_certificate_pem"] == payload["ca_certificate_pem"]
    different_worker_id, different_csr = _csr()
    different_request = client.post(
        "/api/host-worker/v1/enrol",
        json={"token": issued["token"], "csr_pem": different_csr.decode("ascii")},
    )
    assert different_worker_id != worker_id
    assert different_request.status_code == 401

    client_certificate = x509.load_pem_x509_certificate(payload["certificate_pem"].encode("ascii"))
    ca_certificate = x509.load_pem_x509_certificate(payload["ca_certificate_pem"].encode("ascii"))
    ca_certificate.public_key().verify(client_certificate.signature, client_certificate.tbs_certificate_bytes)
    with sqlite3.connect(database) as connection:
        host_state = connection.execute(
            "SELECT status, worker_id FROM host_worker_hosts WHERE host_id=?",
            (host["host_id"],),
        ).fetchone()
        certificate_count = connection.execute(
            "SELECT COUNT(*) FROM host_worker_certificates WHERE host_id=? AND revoked_at IS NULL",
            (host["host_id"],),
        ).fetchone()[0]
        token_hash = hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest()
        consumed_at = connection.execute(
            "SELECT consumed_at FROM host_worker_enrolments WHERE token_hash=?",
            (token_hash,),
        ).fetchone()[0]
    assert host_state == ("paired", worker_id)
    assert certificate_count == 1
    assert consumed_at is not None


def test_enrolment_rejects_invalid_csr_without_consuming_token(tmp_path, monkeypatch):
    database, host, issued = _setup(tmp_path, monkeypatch)
    HostWorkerCertificateAuthority(tmp_path / "host-worker-ca").initialize()
    with TestClient(app, base_url="https://testserver", headers={"X-Forwarded-Proto": "https"}, client=("127.0.0.1", 8443)) as client:
        response = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": issued["token"], "csr_pem": "not a certificate request"},
        )
    assert response.status_code == 422
    with sqlite3.connect(database) as connection:
        consumed_at = connection.execute(
            "SELECT consumed_at FROM host_worker_enrolments WHERE token_hash=?",
            (hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest(),),
        ).fetchone()[0]
        status = connection.execute(
            "SELECT status FROM host_worker_hosts WHERE host_id=?", (host["host_id"],)
        ).fetchone()[0]
    assert consumed_at is None
    assert status == "pending_pairing"


def test_enrolment_requires_explicitly_initialized_ca(tmp_path, monkeypatch):
    database, host, issued = _setup(tmp_path, monkeypatch)
    _, csr_pem = _csr()
    with TestClient(app, base_url="https://testserver", headers={"X-Forwarded-Proto": "https"}, client=("127.0.0.1", 8443)) as client:
        response = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": issued["token"], "csr_pem": csr_pem.decode("ascii")},
        )
    assert response.status_code == 503
    with sqlite3.connect(database) as connection:
        consumed_at = connection.execute(
            "SELECT consumed_at FROM host_worker_enrolments WHERE token_hash=?",
            (hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest(),),
        ).fetchone()[0]
    assert consumed_at is None


def test_enrolment_rejects_unknown_token_and_extra_request_fields(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    HostWorkerCertificateAuthority(tmp_path / "host-worker-ca").initialize()
    _, csr_pem = _csr()
    with TestClient(app, base_url="https://testserver", headers={"X-Forwarded-Proto": "https"}, client=("127.0.0.1", 8443)) as client:
        unknown = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": "unknown-token", "csr_pem": csr_pem.decode("ascii")},
        )
        extra = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": "unknown-token", "csr_pem": csr_pem.decode("ascii"), "shell": "id"},
        )
    assert unknown.status_code == 401
    assert extra.status_code == 422



def test_enrolment_rejects_direct_non_https_request_without_proxy_evidence(tmp_path, monkeypatch):
    database, host, issued = _setup(tmp_path, monkeypatch)
    _, csr_pem = _csr()
    with TestClient(app, base_url="http://testserver", client=("127.0.0.1", 8080)) as client:
        response = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": issued["token"], "csr_pem": csr_pem.decode("ascii")},
        )
    assert response.status_code == 400
    with sqlite3.connect(database) as connection:
        consumed_at = connection.execute(
            "SELECT consumed_at FROM host_worker_enrolments WHERE token_hash=?",
            (hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest(),),
        ).fetchone()[0]
    assert consumed_at is None



def test_enrolment_rejects_spoofed_https_header_from_untrusted_peer(tmp_path, monkeypatch):
    database, _, issued = _setup(tmp_path, monkeypatch)
    _, csr_pem = _csr()
    with TestClient(
        app,
        base_url="https://testserver",
        headers={"X-Forwarded-Proto": "https"},
        client=("192.0.2.25", 8443),
    ) as client:
        response = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": issued["token"], "csr_pem": csr_pem.decode("ascii")},
        )
    assert response.status_code == 403
    with sqlite3.connect(database) as connection:
        consumed_at = connection.execute(
            "SELECT consumed_at FROM host_worker_enrolments WHERE token_hash=?",
            (hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest(),),
        ).fetchone()[0]
    assert consumed_at is None
