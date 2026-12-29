from __future__ import annotations

import json
import urllib.error
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from orinoco.host_worker.ca import HostWorkerCertificateAuthority
from test_host_worker_enrolment_api import _install_fake_signer
from orinoco_host_worker.identity import prepare_worker_identity
import orinoco_host_worker.heartbeat as heartbeat


class _Response:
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


class _Opener:
    def __init__(self, *, fail: bool = False, status: str = "paired"):
        self.fail = fail
        self.status = status
        self.request = None
        self.timeout = None
        self.body = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        self.body = json.loads(request.data)
        if self.fail:
            raise urllib.error.URLError("simulated connection failure")
        response = {
            "host_id": self.body["host_id"],
            "worker_id": self.body["worker_id"],
            "sequence": self.body["sequence"],
            "received_at": "2026-12-28T22:00:00+00:00",
            "status": self.status,
        }
        return _Response(json.dumps(response).encode("utf-8"))


def _paired_state(tmp_path: Path, monkeypatch, *, heartbeat_url: str | None = "https://worker.example.test"):
    state_dir = tmp_path / "worker-state"
    identity = prepare_worker_identity(state_dir)
    _install_fake_signer(monkeypatch)
    ca = HostWorkerCertificateAuthority(tmp_path / "test-ca")
    issued = ca.issue_client_certificate(identity.csr_pem, expected_worker_id=identity.worker_id)
    ca_cert = x509.load_pem_x509_certificate(issued.ca_certificate_pem)
    pairing_dir = state_dir / "pairing"
    pairing_dir.mkdir(mode=0o700)
    (pairing_dir / "worker-client-cert.pem").write_bytes(issued.certificate_pem)
    (pairing_dir / "worker-client-cert.pem").chmod(0o600)
    (pairing_dir / "worker-ca-cert.pem").write_bytes(issued.ca_certificate_pem)
    (pairing_dir / "worker-ca-cert.pem").chmod(0o644)
    metadata = {
        "schema_version": 1,
        "host_id": "host-test-123",
        "installation_id": "installation-test-123",
        "worker_id": identity.worker_id,
        "protocol_version": 1,
        "serial_number": issued.serial_number,
        "certificate_fingerprint_sha256": issued.fingerprint_sha256,
        "ca_fingerprint_sha256": ca_cert.fingerprint(hashes.SHA256()).hex(),
        "not_after": issued.not_after,
        "orinoco_url": "https://orinoco.example.test",
        "heartbeat_url": heartbeat_url,
    }
    metadata_path = pairing_dir / "worker-pairing.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    metadata_path.chmod(0o600)
    return state_dir, metadata, issued


def _snapshot():
    return {
        "schema_version": 1,
        "worker_version": "0.3.0",
        "observed_at": "2026-12-28T22:00:00+00:00",
        "boot_id": "11111111-1111-4111-8111-111111111111",
        "hostname": "private-hostname",
        "os_id": "ubuntu",
        "os_version": "24.04",
        "architecture": "x86_64",
        "python_version": "3.12.0",
        "uptime_seconds": 1234,
        "cpu_count": 4,
        "cpu_load_1m": 0.5,
        "memory_total_bytes": 4096,
        "memory_available_bytes": 2048,
        "root_disk_total_bytes": 8192,
        "root_disk_free_bytes": 4096,
        "wings_service_state": "active",
    }


def test_mtls_heartbeat_sends_only_bounded_health_fields(tmp_path, monkeypatch):
    state_dir, metadata, _ = _paired_state(tmp_path, monkeypatch)
    monkeypatch.setattr(heartbeat, "_read_timer_state", lambda: "active")
    opener = _Opener()
    result = heartbeat.send_authenticated_heartbeat(state_dir=state_dir, snapshot=_snapshot(), opener=opener)

    assert result is not None
    assert result.host_id == metadata["host_id"]
    assert result.worker_id == metadata["worker_id"]
    assert result.sequence == 1
    assert opener.request.full_url == "https://worker.example.test/api/host-worker/v1/heartbeat"
    assert opener.request.get_method() == "POST"
    assert opener.timeout == 10
    assert set(opener.body) == {
        "protocol_version", "host_id", "installation_id", "worker_id",
        "request_id", "sequence", "observed_at", "boot_id", "worker_version",
        "service_state", "timer_state", "self_check",
    }
    assert opener.body["service_state"] == "active"
    assert opener.body["timer_state"] == "active"
    assert opener.body["self_check"] == "pass"
    assert opener.body["request_id"] and len(opener.body["request_id"]) == 32
    assert "hostname" not in opener.body
    assert "cpu_count" not in opener.body
    assert "memory_total_bytes" not in opener.body
    assert "private-hostname" not in opener.request.data.decode("utf-8")


def test_failed_delivery_consumes_sequence_and_next_send_increments(tmp_path, monkeypatch):
    state_dir, _, _ = _paired_state(tmp_path, monkeypatch)
    monkeypatch.setattr(heartbeat, "_read_timer_state", lambda: "unknown")
    failed = _Opener(fail=True)
    with pytest.raises(heartbeat.WorkerHeartbeatError):
        heartbeat.send_authenticated_heartbeat(state_dir=state_dir, snapshot=_snapshot(), opener=failed)
    success = _Opener()
    result = heartbeat.send_authenticated_heartbeat(state_dir=state_dir, snapshot=_snapshot(), opener=success)
    assert result is not None
    assert failed.body["sequence"] == 1
    assert success.body["sequence"] == 2


def test_sequence_reservations_are_atomic_across_workers(tmp_path, monkeypatch):
    state_dir, _, _ = _paired_state(tmp_path, monkeypatch)
    pairing_dir = state_dir / "pairing"
    with ThreadPoolExecutor(max_workers=8) as pool:
        values = list(pool.map(lambda _: heartbeat._next_sequence(pairing_dir), range(24)))
    assert sorted(values) == list(range(1, 25))


def test_corrupt_sequence_state_fails_closed_instead_of_resetting(tmp_path, monkeypatch):
    state_dir, _, _ = _paired_state(tmp_path, monkeypatch)
    sequence = state_dir / "pairing" / "heartbeat-sequence"
    sequence.write_text("not-a-sequence", encoding="ascii")
    sequence.chmod(0o600)
    with pytest.raises(heartbeat.WorkerHeartbeatError, match="refusing to reset"):
        heartbeat._next_sequence(sequence.parent)


def test_paired_worker_without_heartbeat_url_remains_local_only(tmp_path, monkeypatch):
    state_dir, _, _ = _paired_state(tmp_path, monkeypatch, heartbeat_url=None)
    assert heartbeat.send_authenticated_heartbeat(state_dir=state_dir, snapshot=_snapshot()) is None
    assert not (state_dir / "pairing" / "heartbeat-sequence").exists()


def test_heartbeat_rejects_certificate_metadata_tampering(tmp_path, monkeypatch):
    state_dir, metadata, _ = _paired_state(tmp_path, monkeypatch)
    metadata["certificate_fingerprint_sha256"] = "0" * 64
    path = state_dir / "pairing" / "worker-pairing.json"
    path.write_text(json.dumps(metadata), encoding="utf-8")
    path.chmod(0o600)
    with pytest.raises(heartbeat.WorkerHeartbeatError, match="certificate chain failed"):
        heartbeat.send_authenticated_heartbeat(state_dir=state_dir, snapshot=_snapshot(), opener=_Opener())


def test_heartbeat_requires_separate_worker_hostname(tmp_path, monkeypatch):
    state_dir, metadata, _ = _paired_state(tmp_path, monkeypatch, heartbeat_url="https://orinoco.example.test")
    with pytest.raises(heartbeat.WorkerHeartbeatError, match="separate worker-only hostname"):
        heartbeat.send_authenticated_heartbeat(state_dir=state_dir, snapshot=_snapshot(), opener=_Opener())


def test_heartbeat_service_unit_allows_only_unprivileged_outbound_network_families():
    service = (Path(__file__).resolve().parents[1] / "deploy" / "host-worker" / "orinoco-host-worker.service").read_text(encoding="utf-8")
    assert "User=orinoco-worker" in service
    assert "NoNewPrivileges=true" in service
    assert "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6" in service
    assert "ReadWritePaths=/var/lib/orinoco-host-worker" in service
    assert "sudo" not in service



def test_default_mtls_opener_disables_ambient_proxy_configuration(tmp_path, monkeypatch):
    state_dir, _, _ = _paired_state(tmp_path, monkeypatch)
    monkeypatch.setattr(heartbeat, "_read_timer_state", lambda: "active")
    captured = []
    opener = _Opener()

    def fake_build_opener(*handlers):
        captured.extend(handlers)
        return opener

    monkeypatch.setattr(heartbeat.urllib.request, "build_opener", fake_build_opener)
    result = heartbeat.send_authenticated_heartbeat(state_dir=state_dir, snapshot=_snapshot())
    assert result is not None
    proxy_handlers = [
        handler for handler in captured
        if isinstance(handler, heartbeat.urllib.request.ProxyHandler)
    ]
    assert len(proxy_handlers) == 1
    assert proxy_handlers[0].proxies == {}



def test_mtls_heartbeat_sender_accepts_verified_host_acknowledgement(tmp_path, monkeypatch):
    state_dir, _, _ = _paired_state(tmp_path, monkeypatch)
    monkeypatch.setattr(heartbeat, "_read_timer_state", lambda: "active")
    opener = _Opener(status="verified")
    result = heartbeat.send_authenticated_heartbeat(
        state_dir=state_dir,
        snapshot=_snapshot(),
        opener=opener,
    )
    assert result is not None
    assert result.sequence == 1

class _RenewalOpener:
    def __init__(self, payload):
        self.payload = payload
        self.request = None
        self.timeout = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        self.body = json.loads(request.data)
        return _Response(json.dumps(self.payload).encode("utf-8"))


def test_worker_renews_24_hour_certificate_before_expiry_and_commits_bundle_atomically(tmp_path, monkeypatch):
    state_dir, metadata, issued = _paired_state(tmp_path, monkeypatch)
    metadata["not_after"] = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    metadata_path = state_dir / "pairing" / "worker-pairing.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    payload = {
        "host_id": metadata["host_id"],
        "installation_id": metadata["installation_id"],
        "worker_id": metadata["worker_id"],
        "serial_number": issued.serial_number,
        "fingerprint_sha256": issued.fingerprint_sha256,
        "certificate_pem": issued.certificate_pem.decode("ascii"),
        "ca_certificate_pem": issued.ca_certificate_pem.decode("ascii"),
    }
    opener = _RenewalOpener(payload)
    assert heartbeat.renew_worker_certificate_if_due(state_dir=state_dir, opener=opener) is True
    assert opener.request.full_url == "https://worker.example.test/api/host-worker/v1/renew"
    assert opener.request.get_method() == "POST"
    assert opener.body["csr_pem"].startswith("-----BEGIN CERTIFICATE REQUEST-----")
    updated = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert updated["serial_number"] == issued.serial_number
    assert updated["certificate_fingerprint_sha256"] == issued.fingerprint_sha256
    assert updated["client_certificate_pem"] == issued.certificate_pem.decode("ascii")
    assert updated["renewal_attempt_at"] is None
    assert (state_dir / "pairing" / "worker-client-cert.pem").read_bytes() == issued.certificate_pem
    assert heartbeat.renew_worker_certificate_if_due(state_dir=state_dir, opener=opener) is False


def test_worker_certificate_renewal_has_bounded_retry_cooldown(tmp_path, monkeypatch):
    state_dir, metadata, _ = _paired_state(tmp_path, monkeypatch)
    metadata["not_after"] = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    metadata["renewal_attempt_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    (state_dir / "pairing" / "worker-pairing.json").write_text(json.dumps(metadata), encoding="utf-8")
    opener = _RenewalOpener({})
    assert heartbeat.renew_worker_certificate_if_due(state_dir=state_dir, opener=opener) is False
    assert opener.request is None
