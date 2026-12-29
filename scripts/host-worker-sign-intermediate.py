#!/usr/bin/env python3
"""Sign one constrained Host Worker intermediate CSR using the offline root key."""
from __future__ import annotations

import argparse
import getpass
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root-key", required=True, type=Path)
    parser.add_argument("--root-cert", required=True, type=Path)
    parser.add_argument("--csr", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    for path in (args.root_key, args.root_cert, args.csr, args.output):
        if not path.is_absolute():
            parser.error("all paths must be absolute")
    if args.output.exists():
        parser.error("output already exists; refusing to overwrite")
    password = getpass.getpass("Offline root key passphrase: ")
    try:
        root_key = serialization.load_pem_private_key(args.root_key.read_bytes(), password=password.encode("utf-8"))
        root = x509.load_pem_x509_certificate(args.root_cert.read_bytes())
        csr = x509.load_pem_x509_csr(args.csr.read_bytes())
    except (OSError, ValueError, TypeError) as exc:
        parser.error(f"root material or CSR could not be loaded: {exc}")
    if not isinstance(root_key, Ed25519PrivateKey) or not isinstance(root.public_key(), type(root_key.public_key())):
        parser.error("offline root must use Ed25519")
    if root_key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != root.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo):
        parser.error("offline root private key does not match its certificate")
    if root.subject != root.issuer:
        parser.error("offline root certificate must be self-issued")
    try:
        root.public_key().verify(root.signature, root.tbs_certificate_bytes)
        constraints = root.extensions.get_extension_for_class(x509.BasicConstraints).value
        usage = root.extensions.get_extension_for_class(x509.KeyUsage).value
        csr.extensions
        if not csr.is_signature_valid:
            raise InvalidSignature
    except (InvalidSignature, x509.ExtensionNotFound) as exc:
        parser.error(f"root or CSR signature/constraints are invalid: {exc}")
    now = datetime.now(timezone.utc)
    if root.not_valid_before_utc > now or root.not_valid_after_utc <= now:
        parser.error("offline root is not currently valid")
    if not constraints.ca or constraints.path_length != 1 or not usage.key_cert_sign or not usage.crl_sign:
        parser.error("offline root constraints must be CA=true, path_length=1, keyCertSign and cRLSign")
    expected_subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Host Worker Intermediate CA v1")])
    if csr.subject != expected_subject or len(csr.extensions) != 0:
        parser.error("CSR subject or requested extensions do not match the fixed intermediate profile")
    if not isinstance(csr.public_key(), Ed25519PrivateKey.__mro__[1]):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        if not isinstance(csr.public_key(), Ed25519PublicKey):
            parser.error("intermediate CSR must use Ed25519")
    cert = (x509.CertificateBuilder().subject_name(expected_subject).issuer_name(root.subject)
        .public_key(csr.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(max(now - timedelta(minutes=5), root.not_valid_before_utc))
        .not_valid_after(min(now + timedelta(days=365), root.not_valid_after_utc))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(csr.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), critical=False)
        .sign(root_key, algorithm=None))
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "wb") as handle:
        handle.write(cert.public_bytes(serialization.Encoding.PEM))
        handle.flush()
        os.fsync(handle.fileno())
    print(f"Intermediate certificate created: {args.output}")
    print("Copy this public certificate and the public root certificate to the signer host.")
    print("Never copy the offline root private key to the signer host.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
