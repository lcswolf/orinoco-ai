"""Strict validation for worker-generated Ed25519 certificate requests.

This module validates public CSR material only. It does not consume enrolment
secrets, issue certificates, persist keys, or mark a host as paired.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.x509.oid import ExtensionOID, NameOID

_MAX_CSR_BYTES = 16 * 1024
_WORKER_ID = re.compile(r"^[0-9a-f]{32}$")


class WorkerCSRValidationError(ValueError):
    """A worker certificate request failed strict identity validation."""


@dataclass(frozen=True)
class ValidatedWorkerCSR:
    """Non-secret identity facts derived from a validated public CSR."""

    worker_id: str
    public_key_fingerprint: str
    csr_sha256: str


def validate_worker_csr(
    csr_pem: bytes,
    *,
    expected_worker_id: str | None = None,
) -> ValidatedWorkerCSR:
    """Validate the exact Ed25519 CSR identity profile emitted by Host Worker.

    The worker ID is the first 128 bits of SHA-256 over the DER SubjectPublicKeyInfo.
    The CSR must contain only a matching common name and one URI SAN of the form
    urn:orinoco:worker:<worker_id>. Additional extensions and SAN entries fail
    closed. The returned values contain no private material.
    """
    if not isinstance(csr_pem, bytes) or not csr_pem or len(csr_pem) > _MAX_CSR_BYTES:
        raise WorkerCSRValidationError("CSR must be non-empty PEM within the size limit.")
    if (
        not csr_pem.startswith(b"-----BEGIN CERTIFICATE REQUEST-----")
        or not csr_pem.rstrip().endswith(b"-----END CERTIFICATE REQUEST-----")
        or csr_pem.count(b"-----BEGIN CERTIFICATE REQUEST-----") != 1
        or csr_pem.count(b"-----END CERTIFICATE REQUEST-----") != 1
    ):
        raise WorkerCSRValidationError("CSR must contain one PEM certificate request.")

    try:
        csr = x509.load_pem_x509_csr(csr_pem)
    except (ValueError, TypeError) as exc:
        raise WorkerCSRValidationError("CSR could not be parsed.") from exc

    try:
        if not csr.is_signature_valid:
            raise WorkerCSRValidationError("CSR signature is invalid.")
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise WorkerCSRValidationError("CSR signature could not be verified.") from exc

    try:
        public_key = csr.public_key()
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise WorkerCSRValidationError("CSR public key could not be read.") from exc
    if not isinstance(public_key, Ed25519PublicKey):
        raise WorkerCSRValidationError("Worker identity must use an Ed25519 public key.")

    public_der = public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    fingerprint = hashlib.sha256(public_der).hexdigest()
    worker_id = fingerprint[:32]
    if expected_worker_id is not None:
        if not isinstance(expected_worker_id, str) or not _WORKER_ID.fullmatch(expected_worker_id):
            raise WorkerCSRValidationError("Expected worker identity is invalid.")
        if not hmac.compare_digest(worker_id, expected_worker_id):
            raise WorkerCSRValidationError("CSR public key does not match the expected worker identity.")

    subject_attributes = [attribute for rdn in csr.subject.rdns for attribute in rdn]
    if (
        len(subject_attributes) != 1
        or subject_attributes[0].oid != NameOID.COMMON_NAME
        or subject_attributes[0].value != worker_id
    ):
        raise WorkerCSRValidationError("CSR subject does not match the derived worker identity.")

    if len(csr.extensions) != 1 or csr.extensions[0].oid != ExtensionOID.SUBJECT_ALTERNATIVE_NAME:
        raise WorkerCSRValidationError("CSR extensions do not match the worker identity profile.")
    san_extension = csr.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
    if san_extension.critical:
        raise WorkerCSRValidationError("Worker identity URI SAN must be non-critical.")
    names = san_extension.value
    uris = [name.value for name in names if isinstance(name, x509.UniformResourceIdentifier)]
    if len(names) != 1 or uris != [f"urn:orinoco:worker:{worker_id}"]:
        raise WorkerCSRValidationError("CSR URI identity does not match the derived worker identity.")

    return ValidatedWorkerCSR(
        worker_id=worker_id,
        public_key_fingerprint=fingerprint,
        csr_sha256=hashlib.sha256(csr_pem).hexdigest(),
    )
