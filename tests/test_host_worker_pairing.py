from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from orinoco_host_worker.identity import prepare_worker_identity
from orinoco_host_worker.pairing import (
    WorkerPairingError,
    _NoRedirect,
    _validate_orinoco_url,
    pair_worker,
    _write_staging_file,
)


class _FakeResponse:
    def __init__(self, payload: bytes, status: int = 200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def getcode(self):
        return self.status

    def read(self, size=-1):
        return self.payload if size < 0 else self.payload[:size]


class _FakeOpener:
    def __init__(self, response):
        self.response = response
        self.request = None
        self.timeout = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        return self.response


def _signed_response(tmp_path: Path, state_dir: Path):
    identity = prepare_worker_identity(state_dir)
    worker_key = serialization.load_pem_private_key(
        (state_dir / "worker-identity-ed25519.pem").read_bytes(), password=None
    )
    now = datetime.now(timezone.utc)
    root_key = Ed25519PrivateKey.generate()
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Test Offline Root")])
    root = (x509.CertificateBuilder().subject_name(root_name).issuer_name(root_name)
        .public_key(root_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .sign(root_key, algorithm=None))
    intermediate_key = Ed25519PrivateKey.generate()
    intermediate_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Test Intermediate")])
    intermediate = (x509.CertificateBuilder().subject_name(intermediate_name).issuer_name(root_name)
        .public_key(intermediate_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .sign(root_key, algorithm=None))
    csr = x509.load_pem_x509_csr(identity.csr_pem)
    leaf = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(intermediate_name)
        .public_key(worker_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(hours=24))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=True)
        .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, critical=False)
        .sign(intermediate_key, algorithm=None))
    leaf_pem = leaf.public_bytes(serialization.Encoding.PEM)
    intermediate_pem = intermediate.public_bytes(serialization.Encoding.PEM)
    root_pem = root.public_bytes(serialization.Encoding.PEM)
    fingerprint = root.fingerprint(hashes.SHA256()).hex()
    issued = {
        "worker_id": identity.worker_id,
        "serial_number": str(leaf.serial_number),
        "fingerprint_sha256": leaf.fingerprint(hashes.SHA256()).hex(),
        "not_before": leaf.not_valid_before_utc.isoformat(),
        "not_after": leaf.not_valid_after_utc.isoformat(),
        "certificate_pem": (leaf_pem + intermediate_pem).decode("ascii"),
        "ca_certificate_pem": root_pem.decode("ascii"),
    }
    return identity, fingerprint, {
        "host_id": "host-test-123",
        "installation_id": "installation-test-123",
        "worker_id": identity.worker_id,
        "protocol_version": 1,
        **{**issued,
            "certificate_pem": issued["certificate_pem"],
            "ca_certificate_pem": issued["ca_certificate_pem"]},
    }



def test_pairing_staging_writer_refuses_overwrite_and_symlinks(tmp_path):
    target = tmp_path / "target"
    target.write_bytes(b"original")
    link = tmp_path / "linked"
    link.symlink_to(target)

    with pytest.raises(WorkerPairingError, match="could not be written safely"):
        _write_staging_file(tmp_path, "target", b"replacement", 0o600)
    with pytest.raises(WorkerPairingError, match="could not be written safely"):
        _write_staging_file(tmp_path, "linked", b"replacement", 0o600)

    assert target.read_bytes() == b"original"
    assert link.is_symlink()


def test_pairing_staging_writer_rejects_path_names_and_unsupported_modes(tmp_path):
    for name, mode in (("../outside", 0o600), ("nested/file", 0o600), ("file", 0o640)):
        with pytest.raises(WorkerPairingError, match="parameters are invalid"):
            _write_staging_file(tmp_path, name, b"content", mode)


def test_pair_worker_submits_token_and_csr_over_https_and_stores_certificates(tmp_path):
    state_dir = tmp_path / "worker-state"
    identity, ca_fingerprint, payload = _signed_response(tmp_path, state_dir)
    opener = _FakeOpener(_FakeResponse(json.dumps(payload).encode("utf-8")))

    result = pair_worker(
        orinoco_url="https://orinoco.example.test/",
        token="one-time-secret-token",
        state_dir=state_dir,
        expected_ca_fingerprint_sha256=ca_fingerprint,
        opener=opener,
    )

    assert opener.request.full_url == "https://orinoco.example.test/api/host-worker/v1/enrol"
    assert opener.request.get_method() == "POST"
    assert opener.timeout == 15
    body = json.loads(opener.request.data)
    assert body["token"] == "one-time-secret-token"
    assert body["csr_pem"] == identity.csr_pem.decode("ascii")
    assert "one-time-secret-token" not in opener.request.full_url
    assert result.host_id == "host-test-123"
    assert result.worker_id == identity.worker_id
    assert result.serial_number == payload["serial_number"]
    assert len(x509.load_pem_x509_certificates((state_dir / "pairing" / "worker-client-cert.pem").read_bytes())) == 2

    pairing_dir = state_dir / "pairing"
    client_cert = pairing_dir / "worker-client-cert.pem"
    ca_cert = pairing_dir / "worker-ca-cert.pem"
    metadata_file = pairing_dir / "worker-pairing.json"
    assert pairing_dir.stat().st_mode & 0o777 == 0o700
    assert client_cert.is_file()
    assert ca_cert.is_file()
    assert metadata_file.is_file()
    assert client_cert.stat().st_mode & 0o777 == 0o600
    assert ca_cert.stat().st_mode & 0o777 == 0o644
    assert metadata_file.stat().st_mode & 0o777 == 0o600
    metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
    assert metadata["worker_id"] == identity.worker_id
    assert metadata["host_id"] == "host-test-123"
    assert metadata["installation_id"] == "installation-test-123"
    assert metadata["heartbeat_url"] is None
    assert "token" not in metadata
    assert b"PRIVATE KEY" not in client_cert.read_bytes()
    assert b"PRIVATE KEY" not in ca_cert.read_bytes()
    with pytest.raises(WorkerPairingError, match="already has a pairing bundle"):
        pair_worker(
            orinoco_url="https://orinoco.example.test",
            token="another-token",
            state_dir=state_dir,
            expected_ca_fingerprint_sha256=ca_fingerprint,
            opener=opener,
        )
    assert opener.request.data == json.dumps(
        {"token": "one-time-secret-token", "csr_pem": identity.csr_pem.decode("ascii")},
        separators=(",", ":"),
    ).encode("utf-8")


def test_pair_worker_rejects_certificate_for_another_worker(tmp_path):
    state_dir = tmp_path / "worker-state"
    identity, ca_fingerprint, payload = _signed_response(tmp_path, state_dir)
    payload["worker_id"] = "0" * 32
    opener = _FakeOpener(_FakeResponse(json.dumps(payload).encode("utf-8")))
    with pytest.raises(WorkerPairingError, match="different worker identity"):
        pair_worker(
            orinoco_url="https://orinoco.example.test",
            token="one-time-secret-token",
            state_dir=state_dir,
            expected_ca_fingerprint_sha256=ca_fingerprint,
            opener=opener,
        )
    assert not (state_dir / "pairing" / "worker-client-cert.pem").exists()


def test_pair_worker_rejects_certificate_signed_by_untrusted_ca(tmp_path):
    state_dir = tmp_path / "worker-state"
    identity, ca_fingerprint, payload = _signed_response(tmp_path, state_dir)
    other_state = tmp_path / "other-worker"
    _, other_fingerprint, other_payload = _signed_response(tmp_path, other_state)
    payload["ca_certificate_pem"] = other_payload["ca_certificate_pem"]
    opener = _FakeOpener(_FakeResponse(json.dumps(payload).encode("utf-8")))
    with pytest.raises(WorkerPairingError, match="fingerprint does not match|chain"):
        pair_worker(
            orinoco_url="https://orinoco.example.test",
            token="one-time-secret-token",
            state_dir=state_dir,
            expected_ca_fingerprint_sha256=ca_fingerprint,
            opener=opener,
        )
    assert not (state_dir / "pairing" / "worker-client-cert.pem").exists()


@pytest.mark.parametrize(
    "url",
    [
        "http://orinoco.example.test",
        "https://user:password@orinoco.example.test",
        "https://orinoco.example.test/path",
        "https://orinoco.example.test/?token=secret",
        "https://orinoco.example.test/#fragment",
    ],
)
def test_pairing_requires_https_origin_without_credentials_or_paths(url):
    with pytest.raises(WorkerPairingError):
        _validate_orinoco_url(url)


def test_pairing_url_supports_ipv6_and_explicit_port():
    assert _validate_orinoco_url("https://[2001:db8::1]:8443/") == "https://[2001:db8::1]:8443"


def test_redirect_handler_never_forwards_enrolment_request():
    handler = _NoRedirect()
    request = urllib.request.Request(
        "https://orinoco.example.test/api/host-worker/v1/enrol",
        data=b"secret",
        method="POST",
    )
    assert handler.redirect_request(request, None, 307, "Temporary Redirect", {}, "https://attacker.example/") is None



def test_pair_worker_rejects_ca_fingerprint_mismatch(tmp_path):
    state_dir = tmp_path / "worker-state"
    identity, ca_fingerprint, payload = _signed_response(tmp_path, state_dir)
    opener = _FakeOpener(_FakeResponse(json.dumps(payload).encode("utf-8")))
    with pytest.raises(WorkerPairingError, match="fingerprint does not match"):
        pair_worker(
            orinoco_url="https://orinoco.example.test",
            token="one-time-secret-token",
            state_dir=state_dir,
            expected_ca_fingerprint_sha256="0" * 64 if ca_fingerprint != "0" * 64 else "1" * 64,
            opener=opener,
        )
    assert not (state_dir / "pairing").exists()



def test_pair_worker_persists_dedicated_heartbeat_endpoint(tmp_path):
    state_dir = tmp_path / "worker-state"
    identity, ca_fingerprint, payload = _signed_response(tmp_path, state_dir)
    opener = _FakeOpener(_FakeResponse(json.dumps(payload).encode("utf-8")))
    pair_worker(
        orinoco_url="https://orinoco.example.test",
        heartbeat_url="https://worker.example.test",
        token="one-time-secret-token",
        state_dir=state_dir,
        expected_ca_fingerprint_sha256=ca_fingerprint,
        opener=opener,
    )
    metadata = json.loads((state_dir / "pairing" / "worker-pairing.json").read_text(encoding="utf-8"))
    assert metadata["heartbeat_url"] == "https://worker.example.test"


def test_pair_worker_rejects_heartbeat_endpoint_on_browser_hostname(tmp_path):
    state_dir = tmp_path / "worker-state"
    identity, ca_fingerprint, payload = _signed_response(tmp_path, state_dir)
    opener = _FakeOpener(_FakeResponse(json.dumps(payload).encode("utf-8")))
    with pytest.raises(WorkerPairingError, match="separate worker-only hostname"):
        pair_worker(
            orinoco_url="https://orinoco.example.test",
            heartbeat_url="https://orinoco.example.test:8443",
            token="one-time-secret-token",
            state_dir=state_dir,
            expected_ca_fingerprint_sha256=ca_fingerprint,
            opener=opener,
        )
    assert opener.request is None