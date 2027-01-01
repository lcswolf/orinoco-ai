from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from orinoco_host_worker_signer.service import CRL_LIFETIME, IntermediateSigner, SignerError, serve
from orinoco.host_worker_signer_client import HostWorkerSignerClient


def _write_ca_chain(directory: Path) -> None:
    directory.mkdir(mode=0o700)
    now = datetime.now(timezone.utc)
    root_key = Ed25519PrivateKey.generate()
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Offline Root")])
    root = (x509.CertificateBuilder().subject_name(root_name).issuer_name(root_name)
        .public_key(root_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .sign(root_key, algorithm=None))
    intermediate_key = Ed25519PrivateKey.generate()
    intermediate_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Host Worker Intermediate")])
    intermediate = (x509.CertificateBuilder().subject_name(intermediate_name).issuer_name(root_name)
        .public_key(intermediate_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .sign(root_key, algorithm=None))
    (directory / "intermediate-key.pem").write_bytes(intermediate_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (directory / "intermediate-cert.pem").write_bytes(intermediate.public_bytes(serialization.Encoding.PEM))
    (directory / "root-cert.pem").write_bytes(root.public_bytes(serialization.Encoding.PEM))
    for path in directory.iterdir():
        path.chmod(0o600 if path.name == "intermediate-key.pem" else 0o644)


def _csr(worker_id: str = "a" * 32) -> str:
    key = Ed25519PrivateKey.generate()
    csr = (x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, worker_id)]))
        .add_extension(x509.SubjectAlternativeName([
            x509.UniformResourceIdentifier(f"urn:orinoco:worker:{worker_id}")]), critical=False)
        .sign(key, algorithm=None))
    return csr.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _signer(tmp_path: Path) -> IntermediateSigner:
    state = tmp_path / "state"
    _write_ca_chain(state)
    return IntermediateSigner(state, allowed_app_uid=os.geteuid(), audit_path=tmp_path / "audit" / "issuance.jsonl")


def test_status_exposes_only_public_root_and_fingerprint(tmp_path):
    signer = _signer(tmp_path)
    result = signer.handle(os.geteuid(), {"operation": "status"})
    assert result["ok"] is True
    assert "BEGIN CERTIFICATE" in result["result"]["root_certificate_pem"]
    assert len(result["result"]["root_fingerprint_sha256"]) == 64
    assert "PRIVATE KEY" not in result["result"]["root_certificate_pem"]


def test_issue_returns_leaf_and_intermediate_chain_with_24_hour_lifetime(tmp_path):
    signer = _signer(tmp_path)
    result = signer.handle(os.geteuid(), {
        "operation": "issue_worker_certificate", "worker_id": "a" * 32, "csr_pem": _csr()
    })["result"]
    certificates = result["certificate_pem"].split("-----END CERTIFICATE-----")
    assert len([item for item in certificates if "BEGIN CERTIFICATE" in item]) == 2
    leaf = x509.load_pem_x509_certificate((certificates[0] + "-----END CERTIFICATE-----\n").encode())
    assert leaf.not_valid_after_utc - leaf.not_valid_before_utc == timedelta(hours=24, minutes=2)
    assert result["worker_id"] == "a" * 32
    audit = (tmp_path / "audit" / "issuance.jsonl").read_text()
    event = json.loads(audit)
    assert event["event"] == "certificate_issued"
    assert event["serial"] == result["serial_number"]
    assert "csr_pem" not in event


def test_rejects_unapproved_peer_uid(tmp_path):
    signer = _signer(tmp_path)
    with pytest.raises(SignerError, match="not authorised"):
        signer.handle(os.geteuid() + 1, {"operation": "status"})


def test_rejects_unknown_operation_fields_and_caller_lifetime(tmp_path):
    signer = _signer(tmp_path)
    with pytest.raises(SignerError, match="not permitted"):
        signer.handle(os.geteuid(), {"operation": "issue_worker_certificate",
            "worker_id": "a" * 32, "csr_pem": _csr(), "lifetime_hours": 720})


def test_rejects_worker_identity_mismatch(tmp_path):
    signer = _signer(tmp_path)
    with pytest.raises(SignerError, match="subject does not match"):
        signer.issue(_csr("b" * 32), "a" * 32)


def test_rejects_unprovisioned_or_incomplete_signer_state(tmp_path):
    signer = IntermediateSigner(tmp_path / "missing", allowed_app_uid=os.geteuid(),
        audit_path=tmp_path / "audit.jsonl")
    with pytest.raises(SignerError, match="state directory is unavailable"):
        signer.status()


def test_revocation_persists_and_publishes_signed_crl(tmp_path):
    public_dir = tmp_path / "public"
    public_dir.mkdir(mode=0o750)
    signer = _signer(tmp_path)
    signer.public_crl_path = public_dir / "worker-intermediate.crl.pem"
    issued = signer.issue(_csr(), "a" * 32)
    revoked = signer.handle(os.geteuid(), {
        "operation": "revoke_worker_certificate", "serial_number": issued["serial_number"]
    })["result"]
    assert revoked["revoked"] is True
    status = signer.status()
    crl = x509.load_pem_x509_crl(status["crl_pem"].encode("ascii"))
    assert status["crl_number"] == revoked["crl_number"]
    assert crl.next_update_utc - crl.last_update_utc == CRL_LIFETIME
    assert any(item.serial_number == int(issued["serial_number"]) for item in crl)
    intermediate = x509.load_pem_x509_certificate(status["intermediate_certificate_pem"].encode("ascii"))
    intermediate.public_key().verify(crl.signature, crl.tbs_certlist_bytes)
    published = signer.public_crl_path.read_bytes()
    assert published == status["crl_pem"].encode("ascii")
    assert signer.public_crl_path.stat().st_mode & 0o777 == 0o640
    assert signer.revoke(issued["serial_number"])["crl_number"] == revoked["crl_number"]


def test_revocation_rejects_invalid_serial_and_unapproved_operation_fields(tmp_path):
    signer = _signer(tmp_path)
    with pytest.raises(SignerError, match="serial is invalid"):
        signer.revoke("../bad")
    with pytest.raises(SignerError, match="not permitted"):
        signer.handle(os.geteuid(), {
            "operation": "revoke_worker_certificate", "serial_number": "123", "reason": "anything"
        })


def test_unix_socket_server_and_orinoco_client_complete_status_handshake(tmp_path):
    signer = _signer(tmp_path)
    socket_path = tmp_path / "run" / "signer.sock"
    stop = threading.Event()
    thread = threading.Thread(target=serve, args=(socket_path, signer), kwargs={"stop_event": stop}, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            if socket_path.exists():
                break
            __import__("time").sleep(0.02)
        result = HostWorkerSignerClient(socket_path).status()
        assert result["ready"] is True
        assert len(result["root_fingerprint_sha256"]) == 64
        assert result["crl_number"] >= 1
    finally:
        stop.set()
        thread.join(timeout=2)
    assert not thread.is_alive()
    assert not socket_path.exists()

def test_public_crl_publication_fails_closed_for_unsafe_directory(tmp_path):
    public_dir = tmp_path / "public"
    public_dir.mkdir(mode=0o700)
    signer = _signer(tmp_path)
    signer.public_crl_path = public_dir / "worker-intermediate.crl.pem"
    public_dir.chmod(0o777)
    with pytest.raises(SignerError, match="public CRL directory"):
        signer.status()


def test_public_crl_publication_refuses_symlink_directory(tmp_path):
    real_dir = tmp_path / "real-public"
    real_dir.mkdir(mode=0o700)
    link_dir = tmp_path / "public-link"
    link_dir.symlink_to(real_dir, target_is_directory=True)
    signer = _signer(tmp_path)
    signer.public_crl_path = link_dir / "worker-intermediate.crl.pem"
    with pytest.raises(SignerError, match="public CRL directory"):
        signer.status()
