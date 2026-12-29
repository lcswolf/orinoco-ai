#!/usr/bin/env python3
"""Create the offline Host Worker root CA on a disconnected operator workstation."""
from __future__ import annotations

import argparse
import getpass
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    output = args.output_dir.expanduser()
    if not output.is_absolute():
        parser.error("--output-dir must be an absolute path")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    key_path = output / "host-worker-offline-root-key.pem"
    cert_path = output / "host-worker-offline-root-cert.pem"
    password = getpass.getpass("New offline root key passphrase: ")
    confirm = getpass.getpass("Confirm passphrase: ")
    if len(password) < 20 or password != confirm:
        parser.error("passphrases must match and contain at least 20 characters")
    key = Ed25519PrivateKey.generate()
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Host Worker Offline Root CA v1")])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, algorithm=None))
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password.encode("utf-8")))
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(key_pem)
        handle.flush()
        os.fsync(handle.fileno())
    fd = os.open(cert_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "wb") as handle:
        handle.write(cert_pem)
        handle.flush()
        os.fsync(handle.fileno())
    print(f"Offline root created: {cert_path}")
    print("Keep the encrypted private key offline and separately backed up.")
    print("Only the public root certificate may be copied to the signer host.")
    print(f"Root SHA-256 fingerprint: {cert.fingerprint(__import__('cryptography').hazmat.primitives.hashes.SHA256()).hex()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
