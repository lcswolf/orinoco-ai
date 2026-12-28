from __future__ import annotations

import json
import urllib.request
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from orinoco.host_worker.ca import HostWorkerCertificateAuthority
from orinoco_host_worker.identity import prepare_worker_identity
from orinoco_host_worker.pairing import (
    WorkerPairingError,
    _NoRedirect,
    _validate_orinoco_url,
    pair_worker,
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
    ca = HostWorkerCertificateAuthority(tmp_path / "test-ca")
    ca.initialize()
    issued = ca.issue_client_certificate(
        identity.csr_pem,
        expected_worker_id=identity.worker_id,
    )
    ca_fingerprint = x509.load_pem_x509_certificate(issued.ca_certificate_pem).fingerprint(hashes.SHA256()).hex()
    return identity, ca_fingerprint, {
        "host_id": "host-test-123",
        "installation_id": "installation-test-123",
        "worker_id": identity.worker_id,
        "protocol_version": 1,
        "serial_number": issued.serial_number,
        "fingerprint_sha256": issued.fingerprint_sha256,
        "not_before": issued.not_before,
        "not_after": issued.not_after,
        "certificate_pem": issued.certificate_pem.decode("ascii"),
        "ca_certificate_pem": issued.ca_certificate_pem.decode("ascii"),
    }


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
    other_ca = HostWorkerCertificateAuthority(tmp_path / "other-ca")
    other_ca.initialize()
    other_issued = other_ca.issue_client_certificate(
        identity.csr_pem,
        expected_worker_id=identity.worker_id,
    )
    payload["ca_certificate_pem"] = other_issued.ca_certificate_pem.decode("ascii")
    opener = _FakeOpener(_FakeResponse(json.dumps(payload).encode("utf-8")))
    with pytest.raises(WorkerPairingError, match="trust checks"):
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
