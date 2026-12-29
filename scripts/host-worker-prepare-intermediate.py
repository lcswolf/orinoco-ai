#!/usr/bin/env python3
"""Generate the online intermediate key and CSR on the dedicated signer host."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from cryptography import x509


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", default="/var/lib/orinoco-host-worker-signer", type=Path)
    args = parser.parse_args()
    directory = args.state_dir
    if not directory.is_absolute():
        parser.error("--state-dir must be absolute")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if info.st_uid != os.geteuid() or not directory.is_dir() or directory.is_symlink() or info.st_mode & 0o077:
        parser.error("state directory must be a real, private directory owned by the signer account")
    key_path = directory / "intermediate-key.pem"
    csr_path = directory / "intermediate.csr.pem"
    if key_path.exists() or csr_path.exists():
        parser.error("intermediate key or CSR already exists; refusing to overwrite")
    key = Ed25519PrivateKey.generate()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Host Worker Intermediate CA v1")])
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, algorithm=None)
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    csr_pem = csr.public_bytes(serialization.Encoding.PEM)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(key_pem)
        handle.flush()
        os.fsync(handle.fileno())
    fd = os.open(csr_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(csr_pem)
        handle.flush()
        os.fsync(handle.fileno())
    print(f"Intermediate CSR created: {csr_path}")
    print("Transfer only this CSR to the offline root workstation for signing.")
    print("The intermediate private key stays on this signer host.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
