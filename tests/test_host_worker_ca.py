from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from orinoco.host_worker.ca import HostWorkerCAError, HostWorkerCertificateAuthority


def _worker_csr():
    key = Ed25519PrivateKey.generate()
    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    import hashlib
    worker_id = hashlib.sha256(public_der).hexdigest()[:32]
    csr = (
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
    return worker_id, csr.public_bytes(serialization.Encoding.PEM), key


def test_ca_creates_private_key_and_public_root_certificate(tmp_path: Path):
    directory = tmp_path / "private-ca"
    ca = HostWorkerCertificateAuthority(directory)
    pem = ca.initialize()
    assert b"BEGIN CERTIFICATE" in pem
    assert directory.stat().st_mode & 0o777 == 0o700
    assert (directory / "host-worker-ca-key.pem").stat().st_mode & 0o777 == 0o600
    assert (directory / "host-worker-ca-cert.pem").stat().st_mode & 0o777 == 0o644
    assert ca.ca_certificate_pem() == pem


def test_ca_issues_short_lived_client_auth_certificate(tmp_path: Path):
    worker_id, csr, worker_key = _worker_csr()
    ca = HostWorkerCertificateAuthority(tmp_path / "ca")
    ca.initialize()
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    result = ca.issue_client_certificate(csr, expected_worker_id=worker_id, now=now, lifetime_days=21)
    certificate = x509.load_pem_x509_certificate(result.certificate_pem)
    root = x509.load_pem_x509_certificate(result.ca_certificate_pem)
    root.public_key().verify(certificate.signature, certificate.tbs_certificate_bytes)
    assert result.worker_id == worker_id
    assert result.serial_number == str(certificate.serial_number)
    assert certificate.issuer == root.subject
    assert certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value == worker_id
    assert certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False
    assert certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value == [ExtendedKeyUsageOID.CLIENT_AUTH]
    assert certificate.extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature is True
    assert certificate.not_valid_after_utc - certificate.not_valid_before_utc == timedelta(days=21, minutes=2)
    assert result.fingerprint_sha256
    assert worker_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ) not in result.certificate_pem
    assert b"PRIVATE KEY" not in result.ca_certificate_pem


def test_ca_rejects_wrong_worker_identity(tmp_path: Path):
    worker_id, csr, _ = _worker_csr()
    wrong = "0" * 32 if worker_id != "0" * 32 else "1" * 32
    ca = HostWorkerCertificateAuthority(tmp_path / "ca")
    with pytest.raises(ValueError, match="expected worker identity"):
        ca.issue_client_certificate(csr, expected_worker_id=wrong)


def test_ca_rejects_naive_issue_time(tmp_path: Path):
    worker_id, csr, _ = _worker_csr()
    ca = HostWorkerCertificateAuthority(tmp_path / "ca")
    with pytest.raises(ValueError, match="timezone-aware"):
        ca.issue_client_certificate(csr, expected_worker_id=worker_id, now=datetime(2026, 12, 28))


def test_ca_rejects_excessive_certificate_lifetime(tmp_path: Path):
    worker_id, csr, _ = _worker_csr()
    ca = HostWorkerCertificateAuthority(tmp_path / "ca")
    with pytest.raises(ValueError, match="between 1 and 90"):
        ca.issue_client_certificate(csr, expected_worker_id=worker_id, lifetime_days=91)


def test_ca_rejects_symlinked_directory(tmp_path: Path):
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = tmp_path / "ca-link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(HostWorkerCAError, match="real directory"):
        HostWorkerCertificateAuthority(link)


def test_ca_rejects_world_accessible_directory(tmp_path: Path):
    directory = tmp_path / "shared-ca"
    directory.mkdir(mode=0o755)
    directory.chmod(0o755)
    with pytest.raises(HostWorkerCAError, match="group or other"):
        HostWorkerCertificateAuthority(directory)


def test_ca_rejects_symlinked_private_key(tmp_path: Path):
    directory = tmp_path / "ca"
    directory.mkdir(mode=0o700)
    target = tmp_path / "outside-key"
    target.write_text("not a key")
    (directory / "host-worker-ca-key.pem").symlink_to(target)
    (directory / "host-worker-ca-cert.pem").write_text("not a cert")
    ca = HostWorkerCertificateAuthority(directory)
    with pytest.raises(HostWorkerCAError, match="regular files"):
        ca.ca_certificate_pem()


def test_ca_rejects_incomplete_keypair_without_regenerating(tmp_path: Path):
    directory = tmp_path / "ca"
    directory.mkdir(mode=0o700)
    (directory / "host-worker-ca-key.pem").write_text("partial")
    ca = HostWorkerCertificateAuthority(directory)
    with pytest.raises(HostWorkerCAError, match="incomplete"):
        ca.ca_certificate_pem()


def test_ca_rejects_invalid_private_key_permissions(tmp_path: Path):
    directory = tmp_path / "ca"
    ca = HostWorkerCertificateAuthority(directory)
    ca.ca_certificate_pem()
    key = directory / "host-worker-ca-key.pem"
    key.chmod(0o644)
    with pytest.raises(HostWorkerCAError, match="owner-only"):
        ca.ca_certificate_pem()



def test_ca_is_not_created_by_read_or_issue_attempt(tmp_path: Path):
    ca = HostWorkerCertificateAuthority(tmp_path / "ca")
    with pytest.raises(HostWorkerCAError, match="not been explicitly initialized"):
        ca.ca_certificate_pem()
    assert not (tmp_path / "ca" / "host-worker-ca-key.pem").exists()


def test_ca_requires_explicit_initialization_before_issuing(tmp_path: Path):
    worker_id, csr, _ = _worker_csr()
    ca = HostWorkerCertificateAuthority(tmp_path / "ca")
    with pytest.raises(HostWorkerCAError, match="not been explicitly initialized"):
        ca.issue_client_certificate(csr, expected_worker_id=worker_id)
