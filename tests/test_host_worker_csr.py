from __future__ import annotations

import hashlib

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from orinoco.host_worker.csr import WorkerCSRValidationError, validate_worker_csr


def _csr(*, key=None, common_name=None, san=None, extra_extension=None):
    key = key or Ed25519PrivateKey.generate()
    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    worker_id = hashlib.sha256(public_der).hexdigest()[:32]
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name or worker_id)])
    )
    builder = builder.add_extension(
        x509.SubjectAlternativeName([
            x509.UniformResourceIdentifier(san or f"urn:orinoco:worker:{worker_id}")
        ]),
        critical=False,
    )
    if extra_extension is not None:
        builder = builder.add_extension(extra_extension, critical=False)
    return worker_id, builder.sign(key, algorithm=None).public_bytes(serialization.Encoding.PEM)


def test_valid_worker_csr_returns_only_derived_public_identity():
    worker_id, pem = _csr()
    result = validate_worker_csr(pem, expected_worker_id=worker_id)
    assert result.worker_id == worker_id
    assert result.public_key_fingerprint.startswith(worker_id)
    assert result.csr_sha256 == hashlib.sha256(pem).hexdigest()
    assert "private" not in repr(result).lower()


@pytest.mark.parametrize("payload", [b"", b"not a CSR", b"-----BEGIN CERTIFICATE REQUEST-----\ninvalid"])
def test_rejects_malformed_or_empty_csr(payload):
    with pytest.raises(WorkerCSRValidationError):
        validate_worker_csr(payload)


def test_rejects_csr_over_size_limit():
    with pytest.raises(WorkerCSRValidationError, match="size limit"):
        validate_worker_csr(b"x" * (16 * 1024 + 1))


def test_rejects_expected_worker_id_mismatch():
    worker_id, pem = _csr()
    wrong = "0" * 32 if worker_id != "0" * 32 else "1" * 32
    with pytest.raises(WorkerCSRValidationError, match="expected worker identity"):
        validate_worker_csr(pem, expected_worker_id=wrong)


def test_rejects_subject_identity_mismatch():
    _, pem = _csr(common_name="not-the-worker-id")
    with pytest.raises(WorkerCSRValidationError, match="subject"):
        validate_worker_csr(pem)


def test_rejects_uri_san_identity_mismatch():
    _, pem = _csr(san="urn:orinoco:worker:wrong")
    with pytest.raises(WorkerCSRValidationError, match="URI identity"):
        validate_worker_csr(pem)


def test_rejects_additional_csr_extensions():
    _, pem = _csr(extra_extension=x509.BasicConstraints(ca=False, path_length=None))
    with pytest.raises(WorkerCSRValidationError, match="extensions"):
        validate_worker_csr(pem)


def test_rejects_non_ed25519_csr():
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "worker")])
    )
    pem = builder.sign(key, algorithm=hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
    with pytest.raises(WorkerCSRValidationError, match="Ed25519"):
        validate_worker_csr(pem)


def test_rejects_subject_with_extra_identity_fields_in_separate_rdns():
    key = Ed25519PrivateKey.generate()
    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    worker_id = hashlib.sha256(public_der).hexdigest()[:32]
    subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, worker_id),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "unexpected"),
    ])
    pem = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
        .add_extension(
            x509.SubjectAlternativeName([
                x509.UniformResourceIdentifier(f"urn:orinoco:worker:{worker_id}")
            ]),
            critical=False,
        )
        .sign(key, algorithm=None)
        .public_bytes(serialization.Encoding.PEM)
    )
    with pytest.raises(WorkerCSRValidationError, match="subject"):
        validate_worker_csr(pem)

 

def test_rejects_subject_with_extra_attribute_in_same_rdn():
    key = Ed25519PrivateKey.generate()
    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    worker_id = hashlib.sha256(public_der).hexdigest()[:32]
    subject = x509.Name([
        x509.RelativeDistinguishedName([
            x509.NameAttribute(NameOID.COMMON_NAME, worker_id),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "unexpected"),
        ])
    ])
    pem = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
        .add_extension(
            x509.SubjectAlternativeName([
                x509.UniformResourceIdentifier(f"urn:orinoco:worker:{worker_id}")
            ]),
            critical=False,
        )
        .sign(key, algorithm=None)
        .public_bytes(serialization.Encoding.PEM)
    )
    with pytest.raises(WorkerCSRValidationError, match="subject"):
        validate_worker_csr(pem)


def test_rejects_multiple_pem_requests_concatenated():
    _, pem = _csr()
    with pytest.raises(WorkerCSRValidationError, match="one PEM"):
        validate_worker_csr(pem + pem)
