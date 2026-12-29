"""Compatibility facade for the separately versioned Host Worker signer.

No CA key is generated, loaded or stored by the Orinoco application process.
All issuance is delegated to the isolated local signer over its fixed UDS API.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from orinoco.host_worker_signer_client import (
    HostWorkerSignerClient,
    HostWorkerSignerClientError,
)


class HostWorkerCAError(RuntimeError):
    """The isolated Host Worker signer is unavailable or unsafe."""


@dataclass(frozen=True)
class IssuedWorkerCertificate:
    worker_id: str
    serial_number: str
    fingerprint_sha256: str
    not_before: str
    not_after: str
    certificate_pem: bytes
    ca_certificate_pem: bytes


class HostWorkerCertificateAuthority:
    """Legacy API facade backed only by the isolated intermediate signer."""

    def __init__(self, ca_directory: Path | None = None):
        # The legacy path is inspected only for the presence of an old key. The
        # web process never opens or reads it. If present, the operator must
        # move it to an offline/root-only archive before the signer is enabled.
        if ca_directory is None:
            from orinoco.db import get_database_path
            ca_directory = get_database_path().parent / "host-worker-ca"
        legacy_key = Path(ca_directory) / "host-worker-ca-key.pem"
        try:
            legacy_key.lstat()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise HostWorkerCAError("Legacy Host Worker CA key path cannot be inspected safely.") from exc
        else:
            raise HostWorkerCAError(
                "A legacy Host Worker CA private key remains in the Orinoco-readable data directory. "
                "Stop Orinoco and move it to a root-only offline archive before enabling the isolated signer."
            )
        self.client = HostWorkerSignerClient()

    def status(self) -> dict[str, object]:
        return self.client.status()

    def is_initialized(self) -> bool:
        try:
            return self.status().get("ready") is True
        except (HostWorkerCAError, HostWorkerSignerClientError):
            return False

    def initialize(self) -> bytes:
        raise HostWorkerCAError(
            "Local CA initialisation is disabled. Provision the separately versioned "
            "Host Worker signer using the offline-root operator procedure."
        )

    def revoke_worker_certificate(self, serial_number: str) -> dict[str, object]:
        return self.client.revoke_worker_certificate(serial_number)

    def ca_certificate_pem(self) -> bytes:
        try:
            return self.client.status()["root_certificate_pem"].encode("ascii")
        except (HostWorkerCAError, HostWorkerSignerClientError, UnicodeError) as exc:
            raise HostWorkerCAError("Isolated Host Worker signer is not ready.") from exc

    def issue_client_certificate(
        self,
        csr_pem: bytes,
        *,
        expected_worker_id: str,
    ) -> IssuedWorkerCertificate:
        try:
            csr_text = csr_pem.decode("ascii")
            status = self.client.status()
            issued = self.client.issue_worker_certificate(
                worker_id=expected_worker_id,
                csr_pem=csr_text,
                expected_root_fingerprint_sha256=status["root_fingerprint_sha256"],
            )
        except (HostWorkerCAError, UnicodeError, HostWorkerSignerClientError, ValueError) as exc:
            raise HostWorkerCAError("Isolated Host Worker signer could not issue the worker certificate safely.") from exc
        return IssuedWorkerCertificate(
            worker_id=issued["worker_id"],
            serial_number=issued["serial_number"],
            fingerprint_sha256=issued["fingerprint_sha256"],
            not_before=issued["not_before"],
            not_after=issued["not_after"],
            certificate_pem=issued["certificate_pem"].encode("ascii"),
            ca_certificate_pem=issued["ca_certificate_pem"].encode("ascii"),
        )