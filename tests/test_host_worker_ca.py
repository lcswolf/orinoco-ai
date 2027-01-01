from __future__ import annotations

from pathlib import Path

import pytest

from orinoco.host_worker.ca import HostWorkerCAError, HostWorkerCertificateAuthority
from orinoco.host_worker import ca as ca_module


ROOT_PEM = "-----BEGIN CERTIFICATE-----\\npublic-root\\n-----END CERTIFICATE-----\\n"
FINGERPRINT = "a" * 64


class _FakeSignerClient:
    def __init__(self):
        self.status_calls = 0
        self.issue_calls = []

    def status(self):
        self.status_calls += 1
        return {
            "ready": True,
            "root_certificate_pem": ROOT_PEM,
            "root_fingerprint_sha256": FINGERPRINT,
        }

    def issue_worker_certificate(self, *, worker_id, csr_pem, expected_root_fingerprint_sha256):
        self.issue_calls.append((worker_id, csr_pem, expected_root_fingerprint_sha256))
        return {
            "worker_id": worker_id,
            "serial_number": "123456",
            "fingerprint_sha256": "b" * 64,
            "not_before": "2026-12-29T00:00:00+00:00",
            "not_after": "2026-12-30T00:00:00+00:00",
            "certificate_pem": "-----BEGIN CERTIFICATE-----\\nleaf+intermediate\\n",
            "ca_certificate_pem": ROOT_PEM,
        }


def test_ca_facade_reads_only_public_status_from_isolated_signer(monkeypatch, tmp_path: Path):
    fake = _FakeSignerClient()
    monkeypatch.setattr(ca_module, "HostWorkerSignerClient", lambda: fake)
    ca = HostWorkerCertificateAuthority(tmp_path / "ignored-legacy-path")
    assert ca.is_initialized() is True
    assert ca.ca_certificate_pem() == ROOT_PEM.encode("ascii")
    assert fake.status_calls == 2
    assert not (tmp_path / "ignored-legacy-path").exists()


def test_ca_facade_never_initializes_an_in_process_ca(monkeypatch, tmp_path: Path):
    fake = _FakeSignerClient()
    monkeypatch.setattr(ca_module, "HostWorkerSignerClient", lambda: fake)
    ca = HostWorkerCertificateAuthority(tmp_path / "ignored-legacy-path")
    with pytest.raises(HostWorkerCAError, match="Local CA initialisation is disabled"):
        ca.initialize()
    assert not (tmp_path / "ignored-legacy-path").exists()


def test_ca_facade_delegates_fixed_certificate_issuance(monkeypatch):
    fake = _FakeSignerClient()
    monkeypatch.setattr(ca_module, "HostWorkerSignerClient", lambda: fake)
    ca = HostWorkerCertificateAuthority()
    result = ca.issue_client_certificate(
        b"-----BEGIN CERTIFICATE REQUEST-----\\npublic-csr\\n",
        expected_worker_id="c" * 32,
    )
    assert result.worker_id == "c" * 32
    assert result.serial_number == "123456"
    assert result.certificate_pem.startswith(b"-----BEGIN CERTIFICATE-----")
    assert fake.issue_calls == [("c" * 32, "-----BEGIN CERTIFICATE REQUEST-----\\npublic-csr\\n", FINGERPRINT)]


def test_ca_facade_fails_closed_when_signer_is_unavailable(monkeypatch):
    class _Unavailable:
        def status(self):
            raise ca_module.HostWorkerSignerClientError("unavailable")

    monkeypatch.setattr(ca_module, "HostWorkerSignerClient", _Unavailable)
    ca = HostWorkerCertificateAuthority()
    assert ca.is_initialized() is False
    with pytest.raises(HostWorkerCAError, match="not ready"):
        ca.ca_certificate_pem()

def test_ca_facade_fails_closed_when_legacy_app_readable_key_remains(monkeypatch, tmp_path: Path):
    fake = _FakeSignerClient()
    monkeypatch.setattr(ca_module, "HostWorkerSignerClient", lambda: fake)
    legacy_dir = tmp_path / "legacy-host-worker-ca"
    legacy_dir.mkdir(mode=0o700)
    (legacy_dir / "host-worker-ca-key.pem").write_text("legacy-private-key", encoding="ascii")
    with pytest.raises(HostWorkerCAError, match="legacy Host Worker CA private key"):
        HostWorkerCertificateAuthority(legacy_dir)
    assert fake.status_calls == 0
