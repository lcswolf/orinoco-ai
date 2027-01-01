"""Public one-time Host Worker enrolment endpoint.

The endpoint accepts only a short-lived one-time token and a strictly validated
public CSR. It never accepts worker private keys or arbitrary host operations.
"""
from __future__ import annotations

from datetime import UTC, datetime
import ipaddress
import os
import re

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from orinoco.db import get_database_path
from .ca import HostWorkerCAError, HostWorkerCertificateAuthority
from .csr import WorkerCSRValidationError, validate_worker_csr
from orinoco.host_worker_signer_client import HostWorkerSignerClientError
from .store import (
    HostWorkerStoreError,
    complete_host_worker_enrolment,
    complete_host_worker_certificate_renewal,
    get_active_host_worker_certificate_binding,
    get_completed_host_worker_enrolment,
    validate_host_worker_enrolment_token,
    record_authenticated_host_worker_heartbeat,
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


def _require_current_signer_crl(binding: dict[str, object]) -> None:
    """Fail closed unless the live signer CRL trusts this exact active certificate."""
    from cryptography import x509

    try:
        signer_status = HostWorkerCertificateAuthority().status()
        if signer_status["root_fingerprint_sha256"] != binding["ca_fingerprint_sha256"]:
            raise HTTPException(status_code=401, detail="Host Worker certificate is not issued by the active signer root.")
        crl = x509.load_pem_x509_crl(str(signer_status["crl_pem"]).encode("ascii"))
        if any(item.serial_number == int(str(binding["serial_number"])) for item in crl):
            raise HTTPException(status_code=401, detail="Host Worker client certificate has been revoked by the signer.")
    except (HostWorkerCAError, HostWorkerSignerClientError) as exc:
        raise HTTPException(status_code=503, detail="Host Worker signer revocation status is unavailable or legacy CA custody is unresolved; request denied.") from exc
    except (KeyError, ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=503, detail="Host Worker signer revocation status is invalid; request denied.") from exc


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
    if not _trusted_host_worker_proxy(request):
        raise HTTPException(status_code=403, detail="Host Worker reverse proxy is not trusted.")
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


class HostWorkerHeartbeatRequest(BaseModel):
    """Small, fixed-schema heartbeat; never accepts logs, paths or commands."""

    model_config = ConfigDict(extra="forbid")

    protocol_version: int = Field(ge=1, le=1, strict=True)
    host_id: str = Field(min_length=36, max_length=36)
    installation_id: str = Field(min_length=1, max_length=128)
    worker_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    sequence: int = Field(ge=1, strict=True)
    observed_at: int = Field(ge=1, strict=True)
    boot_id: str | None = Field(
        default=None,
        strict=True,
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    )
    worker_version: str = Field(min_length=1, max_length=32)
    service_state: str = Field(pattern=r"^(active|inactive|failed|unknown)$")
    timer_state: str = Field(pattern=r"^(active|inactive|failed|unknown)$")
    self_check: str = Field(pattern=r"^(pass|fail|unknown)$")

    @field_validator("installation_id")
    @classmethod
    def installation_id_is_ascii(cls, value: str) -> str:
        if not value.isascii():
            raise ValueError("Installation identity must be ASCII.")
        return value


def _trusted_host_worker_proxy(request: Request) -> bool:
    """Only accept Caddy's mTLS assertions from explicitly trusted proxy peers."""
    raw = os.environ.get("ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS", "")
    if not raw or request.client is None:
        return False
    try:
        peer = ipaddress.ip_address(request.client.host)
        trusted = {
            ipaddress.ip_address(item.strip())
            for item in raw.split(",")
            if item.strip()
        }
    except ValueError:
        return False
    return peer in trusted


class HostWorkerCertificateRenewalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    csr_pem: str = Field(min_length=64, max_length=16 * 1024)


@router.post("/renew")
async def renew_host_worker_certificate(
    payload: HostWorkerCertificateRenewalRequest,
    request: Request,
    response: Response,
) -> dict[str, object]:
    """Renew a worker certificate over its existing verified mTLS connection."""
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not _trusted_host_worker_proxy(request):
        raise HTTPException(status_code=403, detail="Host Worker reverse proxy is not trusted.")
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if forwarded_proto != "https":
        raise HTTPException(status_code=400, detail="Host Worker certificate renewal requires HTTPS.")
    if request.headers.get("x-orinoco-worker-client-verify") != "SUCCESS":
        raise HTTPException(status_code=401, detail="An existing verified Host Worker client certificate is required.")
    current_fingerprint = request.headers.get("x-orinoco-worker-cert-fingerprint", "").strip().lower()
    try:
        binding = get_active_host_worker_certificate_binding(
            certificate_fingerprint_sha256=current_fingerprint,
            database_path=get_database_path(),
        )
    except (ValueError, HostWorkerStoreError) as exc:
        raise HTTPException(status_code=401, detail="Current Host Worker certificate is not authorised for renewal.") from exc
    if binding is None:
        raise HTTPException(status_code=401, detail="Current Host Worker certificate is not active for renewal.")
    worker_uri = request.headers.get("x-orinoco-worker-cert-uri", "")
    if worker_uri != f"urn:orinoco:worker:{binding['worker_id']}":
        raise HTTPException(status_code=401, detail="Host Worker certificate identity does not match the renewal.")
    _require_current_signer_crl(binding)
    try:
        csr_pem = payload.csr_pem.encode("ascii")
        identity = validate_worker_csr(csr_pem, expected_worker_id=str(binding["worker_id"]))
    except (UnicodeEncodeError, WorkerCSRValidationError) as exc:
        raise HTTPException(status_code=422, detail="Renewal CSR does not match the authenticated worker identity.") from exc

    try:
        authority = HostWorkerCertificateAuthority(get_database_path().parent / "host-worker-ca")
        issued = authority.issue_client_certificate(
            csr_pem,
            expected_worker_id=identity.worker_id,
        )
    except (HostWorkerCAError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Isolated Host Worker signer could not renew the certificate.") from exc

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    try:
        leaf = x509.load_pem_x509_certificate(issued.certificate_pem)
        root = x509.load_pem_x509_certificate(issued.ca_certificate_pem)
        renewed = complete_host_worker_certificate_renewal(
            current_certificate_fingerprint_sha256=current_fingerprint,
            worker_id=identity.worker_id,
            csr_sha256=identity.csr_sha256,
            serial_number=issued.serial_number,
            fingerprint_sha256=issued.fingerprint_sha256,
            ca_fingerprint_sha256=root.fingerprint(hashes.SHA256()).hex(),
            issued_at=int(datetime.now(UTC).timestamp()),
            expires_at=int(leaf.not_valid_after_utc.timestamp()),
            certificate_pem=issued.certificate_pem.decode("ascii"),
            ca_certificate_pem=issued.ca_certificate_pem.decode("ascii"),
            database_path=get_database_path(),
        )
    except (ValueError, HostWorkerStoreError, UnicodeError) as exc:
        raise HTTPException(status_code=409, detail="Host Worker certificate renewal could not be committed safely.") from exc
    return _certificate_response(renewed)


@router.post("/heartbeat")
async def receive_host_worker_heartbeat(
    payload: HostWorkerHeartbeatRequest,
    request: Request,
    response: Response,
) -> dict[str, object]:
    """Record a heartbeat only when a trusted proxy asserts verified client mTLS."""
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not _trusted_host_worker_proxy(request):
        raise HTTPException(status_code=403, detail="Host Worker mTLS proxy is not trusted.")
    if request.headers.get("x-orinoco-worker-client-verify") != "SUCCESS":
        raise HTTPException(status_code=401, detail="A verified Host Worker client certificate is required.")
    fingerprint = request.headers.get("x-orinoco-worker-cert-fingerprint", "").lower().replace(":", "")
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise HTTPException(status_code=401, detail="Host Worker client certificate identity is invalid.")
    worker_uri = request.headers.get("x-orinoco-worker-cert-uri", "")
    if worker_uri != f"urn:orinoco:worker:{payload.worker_id}":
        raise HTTPException(status_code=401, detail="Host Worker certificate identity does not match the heartbeat.")
    try:
        binding = get_active_host_worker_certificate_binding(
            certificate_fingerprint_sha256=fingerprint,
            database_path=get_database_path(),
        )
        if binding is None:
            raise HTTPException(status_code=401, detail="Host Worker client certificate is not active.")
        _require_current_signer_crl(binding)
        receipt = record_authenticated_host_worker_heartbeat(
            certificate_fingerprint_sha256=fingerprint,
            worker_id=payload.worker_id,
            host_id=payload.host_id,
            installation_id=payload.installation_id,
            request_id=payload.request_id,
            sequence=payload.sequence,
            observed_at=payload.observed_at,
            boot_id=payload.boot_id,
            worker_version=payload.worker_version,
            service_state=payload.service_state,
            timer_state=payload.timer_state,
            self_check=payload.self_check,
            database_path=get_database_path(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Host Worker heartbeat is invalid.") from exc
    except HostWorkerStoreError as exc:
        raise HTTPException(status_code=409, detail="Host Worker heartbeat was rejected.") from exc
    return receipt