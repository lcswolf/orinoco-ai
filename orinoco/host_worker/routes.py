"""Public one-time Host Worker enrolment endpoint.

The endpoint accepts only a short-lived one-time token and a strictly validated
public CSR. It never accepts worker private keys or arbitrary host operations.
"""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from orinoco.db import get_database_path
from .ca import HostWorkerCAError, HostWorkerCertificateAuthority
from .csr import WorkerCSRValidationError, validate_worker_csr
from .store import (
    HostWorkerStoreError,
    complete_host_worker_enrolment,
    get_completed_host_worker_enrolment,
    validate_host_worker_enrolment_token,
)

router = APIRouter(prefix="/api/host-worker/v1", tags=["host-worker"])


class HostWorkerEnrolmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr
    csr_pem: str = Field(min_length=64, max_length=16 * 1024)


def _certificate_response(record: dict[str, object]) -> dict[str, object]:
    from cryptography import x509

    certificate_pem = str(record["certificate_pem"])
    ca_certificate_pem = str(record["ca_certificate_pem"])
    certificate = x509.load_pem_x509_certificate(certificate_pem.encode("ascii"))
    return {
        "host_id": str(record["host_id"]),
        "installation_id": str(record["installation_id"]),
        "worker_id": str(record["worker_id"]),
        "protocol_version": 1,
        "serial_number": str(record["serial_number"]),
        "fingerprint_sha256": str(record["fingerprint_sha256"]),
        "not_before": certificate.not_valid_before_utc.isoformat(),
        "not_after": certificate.not_valid_after_utc.isoformat(),
        "certificate_pem": certificate_pem,
        "ca_certificate_pem": ca_certificate_pem,
    }


@router.post("/enrol")
async def enrol_host_worker(
    payload: HostWorkerEnrolmentRequest,
    request: Request,
    response: Response,
) -> dict[str, object]:
    """Redeem a one-time token and return the same certificate on safe retries."""
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if forwarded_proto != "https":
        raise HTTPException(status_code=400, detail="Host Worker enrolment is available only through the HTTPS reverse proxy.")

    token = payload.token.get_secret_value()
    try:
        csr_pem = payload.csr_pem.encode("ascii")
        identity = validate_worker_csr(csr_pem)
    except (UnicodeEncodeError, WorkerCSRValidationError) as exc:
        raise HTTPException(status_code=422, detail="Worker certificate request is invalid.") from exc

    database_path = get_database_path()
    try:
        existing = get_completed_host_worker_enrolment(
            token=token,
            worker_id=identity.worker_id,
            csr_sha256=identity.csr_sha256,
            database_path=database_path,
        )
    except ValueError:
        existing = None
    if existing is not None:
        return _certificate_response(existing)

    try:
        binding = validate_host_worker_enrolment_token(token, database_path=database_path)
    except (HostWorkerStoreError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Host Worker enrolment token is invalid or expired.") from exc

    try:
        authority = HostWorkerCertificateAuthority(database_path.parent / "host-worker-ca")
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
            csr_sha256=identity.csr_sha256,
            certificate_pem=issued.certificate_pem.decode("ascii"),
            ca_certificate_pem=issued.ca_certificate_pem.decode("ascii"),
            issued_at=issued_at,
            expires_at=expires_at,
            protocol_version=1,
            database_path=database_path,
        )
    except (HostWorkerStoreError, ValueError) as exc:
        # A concurrent request may have won the one-time redemption race. If it
        # used this same CSR, the next retry will retrieve that committed cert.
        raise HTTPException(status_code=409, detail="Host Worker enrolment could not be completed; retry with the same CSR or issue a new token.") from exc

    if completed["host_id"] != binding["host_id"]:
        raise HTTPException(status_code=409, detail="Host Worker enrolment binding changed.")
    return _certificate_response(completed)
