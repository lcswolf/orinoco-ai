from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID
from cryptography.x509.oid import NameOID

from orinoco.db import create_user, initialise_database
from orinoco.host_worker import ca as ca_module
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


class _FakeIsolatedSigner:
    def __init__(self):
        now = datetime.now(timezone.utc)
        self.root_key = Ed25519PrivateKey.generate()
        self.root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Test Offline Root")])
        self.root = (x509.CertificateBuilder().subject_name(self.root_name).issuer_name(self.root_name)
            .public_key(self.root_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
                key_encipherment=False, data_encipherment=False, key_agreement=False,
                key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
            .sign(self.root_key, algorithm=None))
        self.intermediate_key = Ed25519PrivateKey.generate()
        self.intermediate_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Test Intermediate")])
        self.intermediate = (x509.CertificateBuilder().subject_name(self.intermediate_name).issuer_name(self.root_name)
            .public_key(self.intermediate_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
                key_encipherment=False, data_encipherment=False, key_agreement=False,
                key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
            .sign(self.root_key, algorithm=None))
        self.root_pem = self.root.public_bytes(serialization.Encoding.PEM)
        self.root_fingerprint = self.root.fingerprint(hashes.SHA256()).hex()
        self.revoked_serials: set[int] = set()
        self.crl_number = 1
        self.crl_pem = self._build_crl(now)

    def _build_crl(self, now):
        builder = (x509.CertificateRevocationListBuilder().issuer_name(self.intermediate_name)
            .last_update(now).next_update(now + timedelta(hours=24))
            .add_extension(x509.CRLNumber(self.crl_number), critical=False))
        for serial in sorted(self.revoked_serials):
            builder = builder.add_revoked_certificate(
                x509.RevokedCertificateBuilder().serial_number(serial)
                .revocation_date(now)
                .add_extension(x509.CRLReason(x509.ReasonFlags.unspecified), critical=False)
                .build()
            )
        crl = builder.sign(self.intermediate_key, algorithm=None)
        return crl.public_bytes(serialization.Encoding.PEM)

    def status(self):
        return {"ready": True, "root_certificate_pem": self.root_pem.decode("ascii"),
                "root_fingerprint_sha256": self.root_fingerprint,
                "intermediate_certificate_pem": self.intermediate.public_bytes(serialization.Encoding.PEM).decode("ascii"),
                "crl_pem": self.crl_pem.decode("ascii"), "crl_number": self.crl_number}

    def revoke_worker_certificate(self, serial_number):
        self.revoked_serials.add(int(serial_number))
        self.crl_number += 1
        self.crl_pem = self._build_crl(datetime.now(timezone.utc))
        return {"revoked": True, "serial_number": serial_number, "crl_number": self.crl_number}

    def issue_worker_certificate(self, *, worker_id, csr_pem, expected_root_fingerprint_sha256):
        assert expected_root_fingerprint_sha256 == self.root_fingerprint
        csr = x509.load_pem_x509_csr(csr_pem.encode("ascii"))
        now = datetime.now(timezone.utc)
        leaf = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(self.intermediate_name)
            .public_key(csr.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(hours=24))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                key_encipherment=False, data_encipherment=False, key_agreement=False,
                key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=True)
            .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, critical=False)
            .sign(self.intermediate_key, algorithm=None))
        leaf_der = leaf.public_bytes(serialization.Encoding.DER)
        return {
            "worker_id": worker_id,
            "serial_number": str(leaf.serial_number),
            "fingerprint_sha256": hashlib.sha256(leaf_der).hexdigest(),
            "not_before": leaf.not_valid_before_utc.isoformat(),
            "not_after": leaf.not_valid_after_utc.isoformat(),
            "certificate_pem": (leaf.public_bytes(serialization.Encoding.PEM) +
                self.intermediate.public_bytes(serialization.Encoding.PEM)).decode("ascii"),
            "ca_certificate_pem": self.root_pem.decode("ascii"),
        }


def _install_fake_signer(monkeypatch):
    signer = _FakeIsolatedSigner()
    monkeypatch.setattr(ca_module, "HostWorkerSignerClient", lambda: signer)
    return signer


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
    signer = _install_fake_signer(monkeypatch)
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

    certificate_chain = x509.load_pem_x509_certificates(payload["certificate_pem"].encode("ascii"))
    client_certificate, intermediate_certificate = certificate_chain
    ca_certificate = x509.load_pem_x509_certificate(payload["ca_certificate_pem"].encode("ascii"))
    intermediate_certificate.public_key().verify(client_certificate.signature, client_certificate.tbs_certificate_bytes)
    ca_certificate.public_key().verify(intermediate_certificate.signature, intermediate_certificate.tbs_certificate_bytes)
    assert ca_certificate.fingerprint(hashes.SHA256()).hex() == signer.root_fingerprint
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
    _install_fake_signer(monkeypatch)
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
    _install_fake_signer(monkeypatch)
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

def test_mtls_certificate_renewal_is_bound_to_current_certificate_and_idempotent(tmp_path, monkeypatch):
    database, host, issued = _setup(tmp_path, monkeypatch)
    _install_fake_signer(monkeypatch)
    worker_id, csr_pem = _csr()
    with TestClient(app, base_url="https://testserver", headers={"X-Forwarded-Proto": "https"}, client=("127.0.0.1", 8443)) as client:
        enrolled = client.post(
            "/api/host-worker/v1/enrol",
            json={"token": issued["token"], "csr_pem": csr_pem.decode("ascii")},
        )
        assert enrolled.status_code == 200
        current = enrolled.json()
        headers = {
            "X-Orinoco-Worker-Client-Verify": "SUCCESS",
            "X-Orinoco-Worker-Cert-Fingerprint": current["fingerprint_sha256"],
            "X-Orinoco-Worker-Cert-URI": f"urn:orinoco:worker:{worker_id}",
        }
        renewed = client.post(
            "/api/host-worker/v1/renew",
            headers=headers,
            json={"csr_pem": csr_pem.decode("ascii")},
        )
        repeated = client.post(
            "/api/host-worker/v1/renew",
            headers=headers,
            json={"csr_pem": csr_pem.decode("ascii")},
        )
        wrong_identity = client.post(
            "/api/host-worker/v1/renew",
            headers={**headers, "X-Orinoco-Worker-Cert-URI": "urn:orinoco:worker:" + ("0" * 32)},
            json={"csr_pem": csr_pem.decode("ascii")},
        )
        unauthenticated = client.post(
            "/api/host-worker/v1/renew",
            json={"csr_pem": csr_pem.decode("ascii")},
        )
    assert renewed.status_code == 200
    assert renewed.json()["host_id"] == host["host_id"]
    assert renewed.json()["worker_id"] == worker_id
    assert renewed.json()["serial_number"] != current["serial_number"]
    assert repeated.status_code == 200
    assert repeated.json()["serial_number"] == renewed.json()["serial_number"]
    assert wrong_identity.status_code == 401
    assert unauthenticated.status_code == 401
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT serial_number, revoked_at FROM host_worker_certificates WHERE host_id=? ORDER BY issued_at",
            (host["host_id"],),
        ).fetchall()
    assert len(rows) == 2
    assert all(row[1] is None for row in rows)
