from __future__ import annotations

import json
import os
import time
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from orinoco.host_worker.ca import HostWorkerCertificateAuthority
from orinoco_host_worker.heartbeat import WorkerHeartbeatError, send_heartbeat
from orinoco_host_worker.identity import prepare_worker_identity


class _Response:
    def __init__(self, payload: dict[str, object]):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def getcode(self):
        return 200

    def read(self, size=-1):
        return self.payload if size < 0 else self.payload[:size]


class _Opener:
    def __init__(self):
        self.request = None
        self.timeout = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        body = json.loads(request.data)
        return _Response({
            "host_id": body["host_id"],
            "worker_id": body["worker_id"],
            "sequence": body["sequence"],
            "status": "paired",
        })


def _paired_state(tmp_path: Path) -> tuple[Path, str, str]:
    state_dir = tmp_path / "worker-state"
    identity = prepare_worker_identity(state_dir)
    ca = HostWorkerCertificateAuthority(tmp_path / "ca")
    ca.initialize()
    issued = ca.issue_client_certificate(identity.csr_pem, expected_worker_id=identity.worker_id)
    pairing = state_dir / "pairing"
    pairing.mkdir(mode=0o700)
    metadata = {
        "schema_version": 1,
        "host_id": "host-test-123",
        "installation_id": "installation-test-123",
        "worker_id": identity.worker_id,
        "protocol_version": 1,
        "serial_number": issued.serial_number,
        "certificate_fingerprint_sha256": issued.fingerprint_sha256,
        "ca_fingerprint_sha256": "0" * 64,
        "not_after": issued.not_after,
        "orinoco_url": "https://orinoco.example.test",
        "worker_url": "https://worker.orinoco.example.test",
    }
    metadata_path = pairing / "worker-pairing.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    os.chmod(metadata_path, 0o600)
    cert_path = pairing / "worker-client-cert.pem"
    cert_path.write_bytes(issued.certificate_pem)
    os.chmod(cert_path, 0o600)
    return state_dir, identity.worker_id, "host-test-123"


def test_sender_posts_only_fixed_health_schema_over_mtls_and_persists_sequence(tmp_path):
    state_dir, worker_id, host_id = _paired_state(tmp_path)
    opener = _Opener()
    result = send_heartbeat(
        state_dir,
        now=int(time.time()),
        unit_state=lambda unit: "active" if unit.endswith(".timer") else "inactive",
        opener=opener,
    )
    assert result["status"] == "paired"
    assert opener.request.full_url == "https://worker.orinoco.example.test/api/host-worker/v1/heartbeat"
    assert opener.request.get_method() == "POST"
    assert opener.timeout == 10
    payload = json.loads(opener.request.data)
    assert set(payload) == {
        "protocol_version", "host_id", "installation_id", "worker_id",
        "request_id", "sequence", "observed_at", "worker_version",
        "service_state", "timer_state", "self_check",
    }
    assert payload["host_id"] == host_id
    assert payload["worker_id"] == worker_id
    assert payload["service_state"] == "inactive"
    assert payload["timer_state"] == "active"
    assert payload["self_check"] == "pass"
    assert len(payload["request_id"]) == 32
    assert (state_dir / "pairing" / "heartbeat-sequence.json").read_text() == '{"sequence":1}'
    assert (state_dir / "pairing" / "heartbeat-sequence.json").stat().st_mode & 0o777 == 0o600

    second = send_heartbeat(
        state_dir,
        now=int(time.time()),
        unit_state=lambda unit: "active",
        opener=opener,
    )
    assert second["sequence"] == 2
    assert json.loads(opener.request.data)["sequence"] == 2


def test_sender_rejects_unpaired_or_unsafe_pairing_metadata(tmp_path):
    state_dir = tmp_path / "worker-state"
    state_dir.mkdir(mode=0o700)
    try:
        send_heartbeat(state_dir, opener=_Opener())
    except WorkerHeartbeatError as exc:
        assert "not been paired" in str(exc)
    else:
        raise AssertionError("unpaired worker unexpectedly sent a heartbeat")


def test_sender_refuses_symlinked_client_certificate(tmp_path):
    state_dir, _, _ = _paired_state(tmp_path)
    cert = state_dir / "pairing" / "worker-client-cert.pem"
    outside = tmp_path / "outside.pem"
    outside.write_bytes(cert.read_bytes())
    cert.unlink()
    cert.symlink_to(outside)
    try:
        send_heartbeat(state_dir, opener=_Opener())
    except WorkerHeartbeatError as exc:
        assert "must not be a symlink" in str(exc)
    else:
        raise AssertionError("symlinked certificate unexpectedly accepted")


def test_sender_rejects_unconfigured_worker_url(tmp_path):
    state_dir, _, _ = _paired_state(tmp_path)
    metadata_path = state_dir / "pairing" / "worker-pairing.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["worker_url"] = None
    metadata_path.write_text(json.dumps(metadata))
    os.chmod(metadata_path, 0o600)
    try:
        send_heartbeat(state_dir, opener=_Opener())
    except WorkerHeartbeatError as exc:
        assert "metadata is incomplete" in str(exc)
    else:
        raise AssertionError("missing worker URL unexpectedly accepted")
