from __future__ import annotations

import json
import socket
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from orinoco.host_worker_signer_client import HostWorkerSignerClient, HostWorkerSignerClientError


def _certificate_bundle(worker_id: str = "b" * 32) -> tuple[str, dict[str, object]]:
    now = datetime.now(timezone.utc)
    root_key = Ed25519PrivateKey.generate()
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Offline Root")])
    root = (x509.CertificateBuilder().subject_name(root_name).issuer_name(root_name)
        .public_key(root_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .sign(root_key, algorithm=None))
    intermediate_key = Ed25519PrivateKey.generate()
    intermediate_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Intermediate")])
    intermediate = (x509.CertificateBuilder().subject_name(intermediate_name).issuer_name(root_name)
        .public_key(intermediate_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .sign(root_key, algorithm=None))
    worker_key = Ed25519PrivateKey.generate()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, worker_id)])
    san = x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:orinoco:worker:{worker_id}")])
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).add_extension(san, critical=False).sign(worker_key, algorithm=None)
    leaf = (x509.CertificateBuilder().subject_name(subject).issuer_name(intermediate_name)
        .public_key(worker_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(hours=24))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=True)
        .add_extension(san, critical=False)
        .sign(intermediate_key, algorithm=None))
    pem = lambda cert: cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    fingerprint = root.fingerprint(hashes.SHA256()).hex()
    crl = (x509.CertificateRevocationListBuilder().issuer_name(intermediate_name)
        .last_update(now).next_update(now + timedelta(hours=24))
        .add_extension(x509.CRLNumber(1), critical=False)
        .sign(intermediate_key, algorithm=None))
    result = {
        "worker_id": worker_id,
        "serial_number": str(leaf.serial_number),
        "fingerprint_sha256": leaf.fingerprint(hashes.SHA256()).hex(),
        "not_before": leaf.not_valid_before_utc.isoformat(),
        "not_after": leaf.not_valid_after_utc.isoformat(),
        "certificate_pem": pem(leaf) + pem(intermediate),
        "ca_certificate_pem": pem(root),
    }
    status = {
        "ready": True,
        "root_certificate_pem": pem(root),
        "root_fingerprint_sha256": fingerprint,
        "intermediate_certificate_pem": pem(intermediate),
        "crl_pem": crl.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        "crl_number": 1,
    }
    return csr.public_bytes(serialization.Encoding.PEM).decode("ascii"), {
        "result": result, "status": status, "root_fingerprint": fingerprint, "root_pem": pem(root)
    }


def _one_shot_signer(path: Path, response: dict[str, object], captured: list[dict[str, object]] | None = None):
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)

    def run() -> None:
        try:
            connection, _ = listener.accept()
            with connection:
                with connection.makefile("rb") as stream:
                    request = json.loads(stream.readline(16 * 1024 + 1))
                if captured is not None:
                    captured.append(request)
                connection.sendall((json.dumps(response, separators=(",", ":")) + "\\n").encode())
        finally:
            listener.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_status_checks_root_fingerprint_and_constraints(tmp_path: Path):
    path = tmp_path / "signer.sock"
    _, bundle = _certificate_bundle()
    captured: list[dict[str, object]] = []
    _one_shot_signer(path, {"ok": True, "result": bundle["status"]}, captured)
    result = HostWorkerSignerClient(path).status()
    assert result["root_fingerprint_sha256"] == bundle["root_fingerprint"]
    assert captured == [{"operation": "status"}]


def test_issue_validates_pinned_root_leaf_identity_and_chain(tmp_path: Path):
    path = tmp_path / "signer.sock"
    csr, bundle = _certificate_bundle()
    captured: list[dict[str, object]] = []
    _one_shot_signer(path, {"ok": True, "result": bundle["result"]}, captured)
    result = HostWorkerSignerClient(path).issue_worker_certificate(
        worker_id="b" * 32, csr_pem=csr,
        expected_root_fingerprint_sha256=bundle["root_fingerprint"]
    )
    assert result["worker_id"] == "b" * 32
    assert captured == [{"operation": "issue_worker_certificate", "worker_id": "b" * 32, "csr_pem": csr}]


def test_issue_rejects_root_pin_mismatch(tmp_path: Path):
    path = tmp_path / "signer.sock"
    csr, bundle = _certificate_bundle()
    _one_shot_signer(path, {"ok": True, "result": bundle["result"]})
    wrong = "0" * 64 if bundle["root_fingerprint"] != "0" * 64 else "1" * 64
    with pytest.raises(HostWorkerSignerClientError, match="pinned root"):
        HostWorkerSignerClient(path).issue_worker_certificate(
            worker_id="b" * 32, csr_pem=csr, expected_root_fingerprint_sha256=wrong
        )


@pytest.mark.parametrize("response", [
    b"",
    b"not-json\\n",
    b" " * (96 * 1024 + 1),
    json.dumps({"ok": False, "error": "details"}).encode() + b"\\n",
    json.dumps({"ok": True, "result": []}).encode() + b"\\n",
])
def test_rejects_invalid_signer_responses(tmp_path: Path, response: bytes):
    path = tmp_path / "signer.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)

    def run() -> None:
        try:
            conn, _ = listener.accept()
            with conn:
                conn.recv(16 * 1024)
                conn.sendall(response)
        finally:
            listener.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    with pytest.raises(HostWorkerSignerClientError):
        HostWorkerSignerClient(path).status()
    thread.join(timeout=1)


def test_rejects_relative_socket_path_and_invalid_identity(tmp_path: Path):
    with pytest.raises(ValueError, match="absolute"):
        HostWorkerSignerClient(Path("relative.sock"))
    with pytest.raises(ValueError, match="identity"):
        HostWorkerSignerClient(tmp_path / "signer.sock").issue_worker_certificate(
            worker_id="not-a-worker-id", csr_pem="-----BEGIN CERTIFICATE REQUEST-----",
            expected_root_fingerprint_sha256="a" * 64
        )


def test_revoke_worker_certificate_uses_fixed_serial_operation(tmp_path: Path):
    path = tmp_path / "signer.sock"
    captured: list[dict[str, object]] = []
    _one_shot_signer(path, {"ok": True, "result": {
        "revoked": True, "serial_number": "123456", "crl_number": 9
    }}, captured)
    result = HostWorkerSignerClient(path).revoke_worker_certificate("123456")
    assert result == {"revoked": True, "serial_number": "123456", "crl_number": 9}
    assert captured == [{"operation": "revoke_worker_certificate", "serial_number": "123456"}]


def test_revoke_rejects_invalid_serial_before_socket_access(tmp_path: Path):
    with pytest.raises(ValueError, match="serial"):
        HostWorkerSignerClient(tmp_path / "missing.sock").revoke_worker_certificate("../bad")
