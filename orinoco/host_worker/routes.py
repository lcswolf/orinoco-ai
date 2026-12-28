"""Public one-time Host Worker enrolment endpoint.

The endpoint accepts only a short-lived one-time token and a strictly validated
public CSR. It never accepts worker private keys or arbitrary host operations.
"""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from orinoco.db import get_database_path
from .ca import HostWorkerCAError, HostWorkerCertificateAuthority
from .csr import WorkerCSRValidationError, validate_worker_csr
from .store import (
    HostWorkerStoreError,
    complete_host_worker_enrolment,
    validate_host_worker_enrolment_token,
)

router = APIRouter(prefix="/api/host-worker/v1", tags=["host-worker"])


class HostWorkerEnrolmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr
    csr_pem: str = Field(min_length=64, max_length=16 * 1024)


@router.post("/enrol")
async def enrol_host_worker(
    payload: HostWorkerEnrolmentRequest,
    response: Response,
) -> dict[str, object]:
    """Redeem one pending enrolment token and return its client certificate once."""
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"

    token = payload.token.get_secret_value()
    try:
        binding = validate_host_worker_enrolment_token(
            token,
            database_path=get_database_path(),
        )
    except (HostWorkerStoreError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Host Worker enrolment token is invalid or expired.") from exc

    try:
        csr_pem = payload.csr_pem.encode("ascii")
        identity = validate_worker_csr(csr_pem)
    except (UnicodeEncodeError, WorkerCSRValidationError) as exc:
        raise HTTPException(status_code=422, detail="Worker certificate request is invalid.") from exc

    try:
        authority = HostWorkerCertificateAuthority(get_database_path().parent / "host-worker-ca")
        issued = authority.issue_client_certificate(
            csr_pem,
            expected_worker_id=identity.worker_id,
            lifetime_days=30,
        )
    except HostWorkerCAError as exc:
        raise HTTPException(status_code=503, detail="Host Worker certificate authority is unavailable.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Worker certificate request is invalid.") from exc

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    ca_certificate = x509.load_pem_x509_certificate(issued.ca_certificate_pem)
    client_certificate = x509.load_pem_x509_certificate(issued.certificate_pem)
    issued_at = int(datetime.now(UTC).timestamp())
    expires_at = int(client_certificate.not_valid_after_utc.timestamp())
    ca_fingerprint = ca_certificate.fingerprint(hashes.SHA256()).hex()
    try:
        completed = complete_host_worker_enrolment(
            token=token,
            worker_id=issued.worker_id,
            serial_number=issued.serial_number,
            fingerprint_sha256=issued.fingerprint_sha256,
            ca_fingerprint_sha256=ca_fingerprint,
            issued_at=issued_at,
            expires_at=expires_at,
            protocol_version=1,
            database_path=get_database_path(),
        )
    except (HostWorkerStoreError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="Host Worker enrolment could not be completed; issue a new token.") from exc

    if completed["host_id"] != binding["host_id"]:
        raise HTTPException(status_code=409, detail="Host Worker enrolment binding changed.")
    return {
        "host_id": completed["host_id"],
        "worker_id": issued.worker_id,
        "protocol_version": 1,
        "serial_number": issued.serial_number,
        "fingerprint_sha256": issued.fingerprint_sha256,
        "not_before": issued.not_before,
        "not_after": issued.not_after,
        "certificate_pem": issued.certificate_pem.decode("ascii"),
        "ca_certificate_pem": issued.ca_certificate_pem.decode("ascii"),
    }
