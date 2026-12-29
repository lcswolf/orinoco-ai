"""Administrator-only account management routes."""

from __future__ import annotations

import hmac
import os
import sqlite3
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import Response

from orinoco.auth.sessions import get_session_user
from orinoco.approvals.store import (
    ApprovalError,
    decide_approval_request,
    list_pending_endpoint_approval_requests,
    revoke_approval_request,
)
from pydantic import BaseModel, Field, SecretStr

from orinoco.identity import get_identity, save_pending_identity
from orinoco.db import (
    AccountError,
    User,
    create_user,
    get_assistant_persona,
    get_database_path,
    get_user_by_id,
    update_application_settings,
    initialise_database,
    list_users,
    set_user_active,
    update_assistant_persona,
)

from orinoco.admin.settings_catalog import describe_settings, validate_settings_payload
from orinoco.runtime_settings import get_runtime_setting
from orinoco.discord.credentials import discord_bot_token_configured
from orinoco.research.webpage import SafeFetchError, fetch_public_page
from orinoco.host_worker.store import (
    HostWorkerStoreError,
    create_host_record,
    issue_host_worker_pairing_token,
    list_host_worker_records,
    list_host_worker_certificate_serials,
    revoke_host_worker_record,
    run_host_worker_test_centre_verification,
    start_host_worker_reboot_acceptance,
    verify_host_worker_reboot_acceptance,
)
from orinoco.host_worker_signer_client import HostWorkerSignerClient, HostWorkerSignerClientError
from orinoco.hosting.adaptive_monitoring_store import (
    list_diagnostic_approvals,
    revoke_diagnostic_approval,
)

router = APIRouter(prefix="/api/admin", tags=["administration"])


class HostWorkerCreateRequest(BaseModel):
    """Admin request to register a host against one active customer account."""
    owner_user_id: int = Field(gt=0, strict=True)
    display_name: str = Field(min_length=1, max_length=80)
    is_disposable_test: bool = Field(default=False, strict=True)


class HostWorkerPairingTokenRequest(BaseModel):
    """Short-lived one-time pairing token lifetime."""
    ttl_seconds: int = Field(default=600, ge=60, le=600, strict=True)


class PastebinPublishRequest(BaseModel):
    """Exact preview text confirmed by an administrator before publishing."""
    content: str = Field(min_length=1, max_length=100000)
    snapshot_lines: int = Field(default=500, ge=500, le=2000)
    preview_token: str = Field(min_length=1, max_length=512)


class CreateUserRequest(BaseModel):
    """Validated fields required to create a standard user account."""
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=12, max_length=1024)


class UserStatusRequest(BaseModel):
    """Validated active/suspended state requested by an administrator."""
    active: bool


class AssistantIdentityRequest(BaseModel):
    """Complete administrator-managed identity profile."""
    name: str = Field(max_length=80)
    creator: str = Field(max_length=120)
    organisation: str = Field(max_length=120)
    purpose: str = Field(max_length=500)
    background: str = Field(max_length=1000)
    introduction: str = Field(max_length=500)
    project_url: str = Field(max_length=2048)
    core_personality: str = Field(max_length=1200)
    humour_level: int = Field(ge=0, le=100, strict=True)
    warmth: int = Field(ge=0, le=100, strict=True)
    formality: int = Field(ge=0, le=100, strict=True)
    patience: int = Field(ge=0, le=100, strict=True)
    response_length: str
    language_policy: str
    advanced_guidance: str = Field(max_length=2000)

class EndpointApprovalDecisionRequest(BaseModel):
    """Admin decision for one customer-owned endpoint approval request."""
    owner_user_id: int = Field(gt=0, strict=True)
    approve: bool = Field(strict=True)


class EndpointApprovalOwnerRequest(BaseModel):
    """Owner scope for revoking one customer endpoint approval."""
    owner_user_id: int = Field(gt=0, strict=True)


class ApplicationSettingsRequest(BaseModel):
    """Batch of non-secret administrator settings to stage for a future restart."""
    settings: dict[str, object]


class OperatorCredentialsRequest(BaseModel):
    """Write-only optional integration credentials; omitted fields are unchanged."""

    backup_key: SecretStr | None = None
    backup_s3_access_key_id: SecretStr | None = None
    backup_s3_secret_access_key: SecretStr | None = None
    pastebin_api_key: SecretStr | None = None
    whmcs_api_identifier: SecretStr | None = None
    whmcs_api_secret: SecretStr | None = None
    pterodactyl_application_api_key: SecretStr | None = None


class TrustedKnowledgeSourceCreateRequest(BaseModel):
    """Administrator input for one public research source."""
    url: str = Field(min_length=1, max_length=2048)
    label: str = Field(min_length=1, max_length=120)
    category: str
    priority: str = "normal"
    product: str | None = Field(default=None, max_length=80)
    version: str | None = Field(default=None, max_length=40)
    source_type: str = "website"
    egg_id: str | None = Field(default=None, max_length=128)
    egg_name: str | None = Field(default=None, max_length=120)
    egg_author: str | None = Field(default=None, max_length=120)


class TrustedKnowledgeSourceUpdateRequest(BaseModel):
    """Administrator changes to a registered research source."""
    label: str = Field(min_length=1, max_length=120)
    category: str
    priority: str
    enabled: bool
    product: str | None = Field(default=None, max_length=80)
    version: str | None = Field(default=None, max_length=40)
    source_type: str = "website"
    egg_id: str | None = Field(default=None, max_length=128)
    egg_name: str | None = Field(default=None, max_length=120)
    egg_author: str | None = Field(default=None, max_length=120)


class CustomEggDefinitionCreateRequest(BaseModel):
    """Administrator-supplied JSON for a new, non-executable game server definition draft."""
    definition: dict[str, object]


class AssistantPersonaRequest(BaseModel):
    """Administrator-managed core persona and humour level."""
    core_persona: str = Field(min_length=1, max_length=2000)
    humour_level: int = Field(ge=0, le=100, strict=True)


def _require_csrf(request: Request) -> None:
    """Reject state-changing browser requests without a valid session CSRF token."""
    expected = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token")
    if (
        not isinstance(expected, str)
        or not isinstance(supplied, str)
        or not hmac.compare_digest(expected, supplied)
    ):
        raise HTTPException(status_code=403, detail="Refresh the page and try again.")


def _require_admin(request: Request) -> User:
    """Require a signed-in administrator whose session has not been revoked."""
    return get_session_user(request, require_admin=True)


def _user_response(user: User) -> dict[str, object]:
    """Convert an account into its safe public API representation."""
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "active": user.active,
        "created_at": user.created_at,
    }


@router.get("/host-worker/release")
async def read_host_worker_release(request: Request) -> dict[str, object]:
    """Return the trusted, version-pinned Host Worker release manifest to admins."""
    _require_admin(request)
    from orinoco.host_worker_release import host_worker_release_manifest

    return host_worker_release_manifest()

@router.get("/host-worker/install-script")
async def read_host_worker_install_script(request: Request) -> dict[str, object]:
    """Generate installer text for a verified release; never execute it in Orinoco."""
    _require_admin(request)
    from orinoco.host_worker_release import (
        build_host_worker_install_script,
        host_worker_release_manifest,
    )

    script = build_host_worker_install_script()
    if script is None:
        raise HTTPException(
            status_code=503,
            detail="No verified Host Worker release is configured for this Orinoco build.",
        )
    manifest = host_worker_release_manifest()
    return {
        "component_id": "host-worker",
        "version": manifest["version"],
        "sha256": manifest["sha256"],
        "script": script,
        "execution_boundary": "copy-and-run-explicitly-on-target-host",
    }


@router.get("/host-worker/ca/status")
async def read_host_worker_ca_status(request: Request) -> dict[str, object]:
    """Report CA setup state without creating or exposing private key material."""
    _require_admin(request)
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from orinoco.host_worker.ca import HostWorkerCAError, HostWorkerCertificateAuthority

    try:
        authority = HostWorkerCertificateAuthority(get_database_path().parent / "host-worker-ca")
        initialized = authority.is_initialized()
        if not initialized:
            return {"initialized": False, "fingerprint_sha256": None}
        certificate = x509.load_pem_x509_certificate(authority.ca_certificate_pem())
        return {
            "initialized": True,
            "fingerprint_sha256": certificate.fingerprint(hashes.SHA256()).hex(),
            "subject": certificate.subject.rfc4514_string(),
        }
    except HostWorkerCAError as exc:
        raise HTTPException(status_code=503, detail="Host Worker CA state is unsafe or unavailable.") from exc


@router.post("/host-worker/ca/initialize")
async def initialize_host_worker_ca(request: Request, response: Response) -> dict[str, object]:
    """Reject legacy in-process CA setup; provisioning is an operator host task."""
    _require_csrf(request)
    _require_admin(request)
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    raise HTTPException(
        status_code=410,
        detail="Local CA initialisation is disabled. Provision the separately versioned Host Worker signer using the offline-root operator procedure.",
    )

@router.get("/host-worker/ca/certificate")
async def read_host_worker_ca_certificate(request: Request) -> Response:
    """Return the public CA certificate for an administrator to configure mTLS."""
    _require_admin(request)
    from orinoco.host_worker.ca import HostWorkerCAError, HostWorkerCertificateAuthority

    try:
        authority = HostWorkerCertificateAuthority(get_database_path().parent / "host-worker-ca")
        if not authority.is_initialized():
            raise HTTPException(status_code=409, detail="Host Worker CA has not been initialized.")
        certificate_pem = authority.ca_certificate_pem()
    except HostWorkerCAError as exc:
        raise HTTPException(status_code=503, detail="Host Worker CA is unsafe or unavailable.") from exc
    return Response(
        content=certificate_pem,
        media_type="application/x-pem-file",
        headers={
            "Cache-Control": "no-store, private",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/host-workers")
async def get_host_workers(request: Request) -> dict[str, object]:
    """List Host Worker inventory metadata for administrators only."""
    admin = _require_admin(request)
    try:
        return {
            "hosts": list_host_worker_records(
                requested_by_user_id=admin.id,
                database_path=get_database_path(),
            )
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from exc


@router.post("/host-workers/{host_id}/test-centre/verify")
async def verify_host_worker_latest_evidence(
    host_id: str,
    request: Request,
    response: Response,
) -> dict[str, object]:
    """Evaluate the latest authenticated heartbeat without issuing remote commands."""
    _require_csrf(request)
    admin = _require_admin(request)
    from orinoco.host_worker_release import host_worker_release_manifest

    manifest = host_worker_release_manifest()
    expected_version = manifest.get("version")
    if not isinstance(expected_version, str):
        raise HTTPException(status_code=503, detail="Host Worker release version is unavailable.")
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    try:
        return run_host_worker_test_centre_verification(
            host_id=host_id,
            requested_by_user_id=admin.id,
            expected_worker_version=expected_version,
            database_path=get_database_path(),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Host record not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/host-workers/{host_id}/test-centre/reboot/start")
async def start_host_worker_reboot_test(
    host_id: str,
    request: Request,
    response: Response,
) -> dict[str, object]:
    """Record a reboot baseline for a disposable test host; never reboot it."""
    _require_csrf(request)
    admin = _require_admin(request)
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    try:
        from orinoco.host_worker_release import host_worker_release_manifest
        expected_version = str(host_worker_release_manifest().get("version") or "")
        if not expected_version:
            raise HTTPException(status_code=503, detail="Current Host Worker release version is unavailable.")
        return start_host_worker_reboot_acceptance(
            host_id=host_id,
            requested_by_user_id=admin.id,
            expected_worker_version=expected_version,
            database_path=get_database_path(),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Host record not found.") from exc
    except HostWorkerStoreError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/host-workers/{host_id}/test-centre/reboot/verify")
async def verify_host_worker_reboot_test(
    host_id: str,
    request: Request,
    response: Response,
) -> dict[str, object]:
    """Check for a fresh post-reboot heartbeat from a different kernel boot."""
    _require_csrf(request)
    admin = _require_admin(request)
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    try:
        from orinoco.host_worker_release import host_worker_release_manifest
        expected_version = str(host_worker_release_manifest().get("version") or "")
        if not expected_version:
            raise HTTPException(status_code=503, detail="Current Host Worker release version is unavailable.")
        return verify_host_worker_reboot_acceptance(
            host_id=host_id,
            requested_by_user_id=admin.id,
            expected_worker_version=expected_version,
            database_path=get_database_path(),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="No pending reboot acceptance run exists.") from exc
    except HostWorkerStoreError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/host-workers", status_code=status.HTTP_201_CREATED)
async def add_host_worker(
    payload: HostWorkerCreateRequest,
    request: Request,
) -> dict[str, object]:
    """Create a pending host record for an active customer account."""
    _require_csrf(request)
    admin = _require_admin(request)
    try:
        host = create_host_record(
            owner_user_id=payload.owner_user_id,
            display_name=payload.display_name,
            created_by_user_id=admin.id,
            is_disposable_test=payload.is_disposable_test,
            database_path=get_database_path(),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Active customer account not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"host": host}


@router.post("/host-workers/{host_id}/pairing-token")
async def create_host_worker_pairing_token(
    host_id: str,
    payload: HostWorkerPairingTokenRequest,
    request: Request,
    response: Response,
) -> dict[str, object]:
    """Issue a one-time token to an administrator; never cache or log its value."""
    _require_csrf(request)
    admin = _require_admin(request)
    try:
        issued = issue_host_worker_pairing_token(
            host_id=host_id,
            created_by_user_id=admin.id,
            ttl_seconds=payload.ttl_seconds,
            database_path=get_database_path(),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Host record not found.") from exc
    except HostWorkerStoreError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    return issued


@router.post("/host-workers/{host_id}/revoke")
async def revoke_host_worker(
    host_id: str,
    request: Request,
) -> dict[str, bool]:
    """Revoke a host record and all outstanding pairing tokens."""
    _require_csrf(request)
    admin = _require_admin(request)
    try:
        serials = list_host_worker_certificate_serials(
            host_id=host_id, database_path=get_database_path()
        )
        signer_sync_failed = False
        if serials:
            try:
                signer = HostWorkerSignerClient()
                for serial_number in serials:
                    signer.revoke_worker_certificate(serial_number)
            except HostWorkerSignerClientError:
                signer_sync_failed = True
        revoked = revoke_host_worker_record(
            host_id=host_id,
            revoked_by_user_id=admin.id,
            database_path=get_database_path(),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Host record not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if signer_sync_failed:
        # The application DB revocation above is already effective for every
        # heartbeat. Return a retryable warning because the signer CRL still
        # needs to be synchronised before the next renewal or TLS policy check.
        raise HTTPException(
            status_code=503,
            detail="Host is revoked in Orinoco, but signer CRL synchronisation failed. Retry this revocation after the signer is available.",
        )
    return {"revoked": revoked}


@router.get("/diagnostic-approvals")
async def get_diagnostic_approvals(
    request: Request,
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, object]:
    """Return scoped diagnostic-consent metadata to authorised staff only."""
    _require_admin(request)
    return {
        "approvals": list_diagnostic_approvals(
            limit=limit, include_inactive=True, database_path=get_database_path()
        )
    }


@router.delete("/diagnostic-approvals/{approval_id}")
async def admin_revoke_diagnostic_approval(
    approval_id: str, request: Request
) -> dict[str, bool]:
    """Allow an administrator to revoke a diagnostic approval immediately."""
    _require_csrf(request)
    admin = _require_admin(request)
    try:
        revoked = revoke_diagnostic_approval(
            approval_id=approval_id,
            requester_user_id=admin.id,
            database_path=get_database_path(),
        )
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if not revoked:
        raise HTTPException(status_code=404, detail="That diagnostic approval was not found.")
    return {"revoked": True}


@router.get("/users")
async def get_users(request: Request) -> dict[str, object]:
    """Return account summaries to administrators only."""
    _require_admin(request)
    return {
        "users": [
            _user_response(user)
            for user in list_users(database_path=get_database_path())
        ]
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def add_user(
    payload: CreateUserRequest,
    request: Request,
) -> dict[str, object]:
    """Create a standard account after administrator and CSRF checks."""
    _require_csrf(request)
    _require_admin(request)
    try:
        user = create_user(
            payload.username,
            payload.password,
            role="user",
            database_path=get_database_path(),
        )
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"user": _user_response(user)}


@router.patch("/users/{user_id}")
async def update_user_status(
    user_id: int,
    payload: UserStatusRequest,
    request: Request,
) -> dict[str, bool]:
    """Suspend or reactivate another account without allowing self-lockout."""
    _require_csrf(request)
    admin = _require_admin(request)
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot suspend your own account.")
    try:
        updated = set_user_active(
            user_id,
            payload.active,
            database_path=get_database_path(),
        )
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="User not found.")
    return {"updated": True, "active": payload.active}


@router.get("/identity")
async def read_assistant_identity(request: Request) -> dict[str, object]:
    """Return active and pending identity metadata to administrators only."""
    _require_admin(request)
    return get_identity(database_path=get_database_path())


@router.put("/identity")
async def save_assistant_identity(payload: AssistantIdentityRequest, request: Request) -> dict[str, object]:
    """Save a validated identity profile for activation on the next restart."""
    _require_csrf(request)
    _require_admin(request)
    try:
        return save_pending_identity(payload.model_dump(), database_path=get_database_path())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.get("/persona")
async def read_assistant_persona(request: Request) -> dict[str, object]:
    """Return the global assistant persona to administrators only."""
    _require_admin(request)
    return get_assistant_persona(database_path=get_database_path())


@router.put("/persona")
async def save_assistant_persona(
    payload: AssistantPersonaRequest,
    request: Request,
) -> dict[str, object]:
    """Save the global assistant persona after administrator and CSRF checks."""
    _require_csrf(request)
    _require_admin(request)
    try:
        return update_assistant_persona(
            core_persona=payload.core_persona,
            humour_level=payload.humour_level,
            database_path=get_database_path(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc




def _environment_enabled(name: str, default: bool = False) -> bool:
    """Read a strict boolean environment flag without exposing its value."""
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _module_status(
    name: str,
    description: str,
    enabled: bool,
    configured: bool = True,
    implemented: bool = True,
    control_plane: str = "Orinoco admin settings",
) -> dict[str, object]:
    """Build a safe module summary; never return environment values or credentials."""
    if not implemented:
        state = "not_implemented"
    elif not enabled:
        state = "disabled"
    elif not configured:
        state = "needs_configuration"
    else:
        state = "enabled"
    return {
        "name": name,
        "description": description,
        "state": state,
        "control_plane": control_plane,
        "requires_restart": True,
    }


@router.get("/modules")
async def read_module_status(request: Request) -> dict[str, object]:
    """Return a secret-free view of optional modules for administrators."""
    _require_admin(request)
    from orinoco.operator_credentials import operator_secret_configured
    from orinoco.hosting.credentials import master_encryption_key_status
    encryption_status = master_encryption_key_status(database_path=get_database_path())
    encryption_key_usable = bool(encryption_status["usable"])

    modules = [
        _module_status(
            "Web research",
            "SearXNG search and safe public webpage summaries.",
            bool(get_runtime_setting("modules.web_research")),
            bool(str(get_runtime_setting("research.searxng_url")).strip()),
        ),
        _module_status(
            "Discord text",
            "Optional Discord text assistant and channel participation.",
            bool(get_runtime_setting("modules.discord")),
            discord_bot_token_configured(),
        ),
        _module_status(
            "Pterodactyl hosting support",
            "Customer-linked, read-only server support integration.",
            bool(get_runtime_setting("modules.hosting_support")),
            bool(str(get_runtime_setting("hosting.panel_url")).strip())
            and encryption_key_usable
            and operator_secret_configured("pterodactyl_application_api_key"),
        ),
        _module_status(
            "Proactive hosting monitoring",
            "Read-only scheduled checks for individual customer servers only after explicit per-server opt-in.",
            bool(get_runtime_setting("modules.hosting_monitoring")),
            bool(get_runtime_setting("modules.hosting_support"))
            and bool(str(get_runtime_setting("hosting.panel_url")).strip())
            and encryption_key_usable
            and operator_secret_configured("pterodactyl_application_api_key"),
        ),
        _module_status(
            "Business website indexing",
            "Manually index bounded public pages from the configured business website.",
            True,
            bool(str(get_runtime_setting("business.website_url")).strip()),
            implemented=True,
        ),
        _module_status(
            "Business knowledge",
            "Use operator-indexed public website content as factual context in web chat and Discord.",
            bool(get_runtime_setting("modules.business_knowledge")),
            bool(str(get_runtime_setting("business.website_url")).strip()),
        ),
        _module_status(
            "Sales assistant",
            "Recommend verified active WHMCS products with current prices and order links; read-only, with no order or ticket creation.",
            bool(get_runtime_setting("modules.sales_assistant")),
            bool(str(get_runtime_setting("business.whmcs_url")).strip())
            and operator_secret_configured("whmcs_api_identifier")
            and operator_secret_configured("whmcs_api_secret"),
        ),
        _module_status(
            "Minecraft Java and Bedrock status checks",
            "Read-only Java Server List Ping over TCP or Bedrock RakNet status over UDP, scoped to customer-owned Pterodactyl allocations and exact administrator approval.",
            bool(get_runtime_setting("modules.game_server_status")),
            bool(get_runtime_setting("modules.hosting_support"))
            and bool(str(get_runtime_setting("hosting.panel_url")).strip())
            and encryption_key_usable
            and operator_secret_configured("pterodactyl_application_api_key"),
        ),
        _module_status(
            "Automatic encrypted backups",
            "Optional local encrypted backup scheduler.",
            bool(get_runtime_setting("backups.enabled")),
            operator_secret_configured("backup_key")
            and (
                not str(get_runtime_setting("backups.s3_endpoint")).strip()
                or (
                    bool(str(get_runtime_setting("backups.s3_bucket")).strip())
                    and __import__("orinoco.operator_credentials", fromlist=["operator_secret_configured"]).operator_secret_configured("backup_s3_access_key_id")
                    and __import__("orinoco.operator_credentials", fromlist=["operator_secret_configured"]).operator_secret_configured("backup_s3_secret_access_key")
                )
            ),
        ),
        _module_status(
            "Automatic memory saving",
            "Extract useful non-sensitive facts after chat; users can opt out in their preferences.",
            bool(get_runtime_setting("privacy.auto_save_memories")),
        ),
        _module_status(
            "Voice",
            "Speech recognition and speech output are not implemented yet.",
            False,
            implemented=False,
        ),
    ]
    return {"modules": modules, "controls": "Orinoco admin settings", "restart_required": True}


@router.get("/hosting-monitoring")
async def read_hosting_monitoring_status(request: Request) -> dict[str, object]:
    """Return aggregate monitoring queue health without exposing customer identities."""
    _require_admin(request)
    from orinoco.db import get_hosting_monitoring_scheduler_stats

    return {
        "enabled": bool(get_runtime_setting("modules.hosting_support"))
        and bool(get_runtime_setting("modules.hosting_monitoring")),
        "scheduler": get_hosting_monitoring_scheduler_stats(database_path=get_database_path()),
    }


@router.post("/alerts/{alert_key}/acknowledge")
async def acknowledge_alert(alert_key: str, request: Request) -> dict[str, object]:
    """Record which administrator acknowledged an active operational alert."""
    _require_csrf(request)
    admin = _require_admin(request)
    from orinoco.db import acknowledge_operational_alert

    try:
        return acknowledge_operational_alert(alert_key, admin.id, database_path=get_database_path())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Operational alert not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/alerts")
async def read_operational_alerts(request: Request, active_only: bool = False) -> dict[str, object]:
    """Return bounded, privacy-safe operational alert history to administrators."""
    _require_admin(request)
    from orinoco.db import list_operational_alerts

    alerts = list_operational_alerts(
        active_only=active_only,
        limit=100,
        database_path=get_database_path(),
    )
    return {"alerts": alerts}


@router.get("/health")
async def read_self_health(request: Request) -> dict[str, object]:
    """Return the latest bounded watchdog observations to administrators only."""
    _require_admin(request)
    from orinoco.health_watchdog import read_health_state

    return read_health_state()


@router.get("/components")
async def read_component_registry(request: Request) -> dict[str, object]:
    """Return the declarative, secret-free component registry to administrators."""
    _require_admin(request)
    from orinoco.components import component_registry_snapshot

    return component_registry_snapshot()


@router.get("/diagnostics")
async def read_diagnostics(request: Request) -> dict[str, object]:
    """Run bounded, read-only operational checks for administrators."""
    _require_admin(request)
    from orinoco.diagnostics import run_diagnostics

    return await run_diagnostics()



@router.get("/diagnostics/error-log")
async def download_error_log(request: Request) -> Response:
    """Download a bounded, redacted operational error log for administrators."""
    _require_admin(request)
    from orinoco.diagnostics import build_error_log

    try:
        content = build_error_log()
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="The error log could not be generated safely.") from exc
    return Response(
        content=content,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="orinoco-error-log.txt"',
            "Cache-Control": "no-store, private",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/diagnostics/support-bundle")
async def download_support_bundle(
    request: Request,
    snapshot_lines: int = Query(default=500, alias="snapshot_lines", ge=500, le=2000),
) -> Response:
    """Generate a bounded, privacy-filtered support ZIP for administrators."""
    _require_csrf(request)
    _require_admin(request)
    if snapshot_lines not in {500, 2000}:
        raise HTTPException(status_code=422, detail="Choose either 500 or 2,000 console lines.")
    from orinoco.diagnostics import build_support_bundle

    try:
        bundle = await build_support_bundle(snapshot_lines=snapshot_lines)
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="The support bundle could not be generated safely.") from exc
    return Response(
        content=bundle,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="orinoco-support-bundle.zip"',
            "Cache-Control": "no-store, private",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )

@router.post("/diagnostics/pastebin/preview")
async def preview_pastebin_report(
    request: Request,
    snapshot_lines: int = Query(default=500, alias="snapshot_lines", ge=500, le=2000),
) -> dict[str, str]:
    """Return the exact redacted text an administrator can review before sharing."""
    _require_csrf(request)
    admin = _require_admin(request)
    if snapshot_lines not in {500, 2000}:
        raise HTTPException(status_code=422, detail="Choose either 500 or 2,000 console lines.")
    from orinoco.pastebin import PastebinError, build_pastebin_preview, create_preview_token

    try:
        content = await build_pastebin_preview(snapshot_lines=snapshot_lines)
        preview_token = create_preview_token(
            content, admin_user_id=admin.id, snapshot_lines=snapshot_lines
        )
    except (OSError, RuntimeError, ValueError, PastebinError) as exc:
        raise HTTPException(status_code=503, detail="The redacted Pastebin preview could not be generated.") from exc
    return {"content": content, "preview_token": preview_token}


@router.post("/diagnostics/pastebin/publish")
async def publish_pastebin_report(
    payload: PastebinPublishRequest,
    request: Request,
) -> dict[str, str]:
    """Publish only a fresh, server-reconstructed report identical to the preview."""
    _require_csrf(request)
    admin = _require_admin(request)
    if payload.snapshot_lines not in {500, 2000}:
        raise HTTPException(status_code=422, detail="Choose either 500 or 2,000 console lines.")
    from orinoco.pastebin import (
        PastebinError,
        publish_pastebin_report as publish,
        validate_preview_token,
    )

    try:
        valid_preview = validate_preview_token(
            payload.preview_token,
            payload.content,
            admin_user_id=admin.id,
            snapshot_lines=payload.snapshot_lines,
        )
        if not valid_preview:
            raise HTTPException(status_code=409, detail="The preview expired or was changed. Please preview the report again.")
        url = await publish(payload.content)
    except PastebinError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="The redacted report could not be published safely.") from exc
    return {"url": url}


def _endpoint_approval_response(request) -> dict[str, object]:
    """Expose only the bounded, non-secret endpoint approval details to admins."""
    return {
        "approval_id": request.approval_id,
        "owner_user_id": request.owner_user_id,
        "status": request.status.value,
        "created_at": request.created_at,
        "expires_at": request.expires_at,
        "intent": {
            "tenant_id": request.intent.get("tenant_id"),
            "provider_id": request.intent.get("provider_id"),
            "resource_id": request.intent.get("resource_id"),
            "operation": request.intent.get("operation"),
            "payload": request.intent.get("payload"),
        },
    }


@router.get("/approvals/game-servers")
async def list_game_server_endpoint_approvals(request: Request) -> dict[str, object]:
    """List pending customer endpoint requests for the active administrator."""
    _require_admin(request)
    try:
        requests = list_pending_endpoint_approval_requests(
            database_path=get_database_path()
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"approvals": [_endpoint_approval_response(item) for item in requests]}


@router.post("/approvals/game-servers/{approval_id}/decision")
async def decide_game_server_endpoint_approval(
    approval_id: str,
    payload: EndpointApprovalDecisionRequest,
    request: Request,
) -> dict[str, object]:
    """Approve/reject one exact endpoint request as an active administrator."""
    _require_csrf(request)
    admin = _require_admin(request)
    if not approval_id or len(approval_id) > 64:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    try:
        result = decide_approval_request(
            approval_id,
            payload.owner_user_id,
            approve=payload.approve,
            actor_user_id=admin.id,
            database_path=get_database_path(),
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"approval": _endpoint_approval_response(result)}


@router.post("/approvals/game-servers/{approval_id}/revoke")
async def revoke_game_server_endpoint_approval(
    approval_id: str,
    payload: EndpointApprovalOwnerRequest,
    request: Request,
) -> dict[str, bool]:
    """Revoke one approved endpoint permission as an active administrator."""
    _require_csrf(request)
    admin = _require_admin(request)
    if not approval_id or len(approval_id) > 64:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    try:
        revoked = revoke_approval_request(
            approval_id,
            payload.owner_user_id,
            actor_user_id=admin.id,
            database_path=get_database_path(),
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not revoked:
        raise HTTPException(status_code=404, detail="Active approval request not found.")
    return {"revoked": True}



@router.get("/actions")
async def read_action_history(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=1000000),
    status_filter: str | None = Query(default=None, alias="status"),
    actor_user_id: int | None = Query(default=None, ge=1),
    server_identifier: str | None = Query(default=None, min_length=1, max_length=128),
    operation: str | None = Query(default=None, min_length=1, max_length=80),
    source: str | None = Query(default=None, min_length=1, max_length=32),
    created_from: str | None = Query(default=None, min_length=10, max_length=10),
    created_to: str | None = Query(default=None, min_length=10, max_length=10),
) -> dict[str, object]:
    """Return the cross-customer action audit stream to administrators only."""
    _require_admin(request)
    from orinoco.actions.audit import ActionAuditError, list_action_events
    from orinoco.hosting.power_actions import reconcile_customer_power_action_history

    try:
        recent = list_action_events(limit=500)
        owner_ids = {
            event.get("actor_user_id")
            for event in recent
            if isinstance(event.get("actor_user_id"), int)
            and event.get("status") == "awaiting_confirmation"
            and event.get("approval_id")
        }
        for owner_id in owner_ids:
            reconcile_customer_power_action_history(int(owner_id))
        events = list_action_events(
            limit=limit,
            offset=offset,
            status=status_filter,
            actor_user_id=actor_user_id,
            server_identifier=server_identifier,
            operation=operation,
            source=source,
            created_from=created_from,
            created_to=created_to,
        )
    except ActionAuditError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"events": events, "limit": limit, "offset": offset}


@router.get("/actions/log")
async def download_action_log(request: Request) -> Response:
    """Download the redacted, rotated JSONL action log for administrators."""
    _require_admin(request)
    from orinoco.actions.audit import read_action_log

    try:
        content = read_action_log()
    except (OSError, UnicodeError) as exc:
        raise HTTPException(status_code=503, detail="The action log could not be read safely.") from exc
    return Response(
        content=content,
        media_type="application/x-ndjson; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="orinoco-actions.jsonl"',
            "Cache-Control": "no-store, private",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/capabilities")
async def read_capability_registry(request: Request) -> dict[str, object]:
    """Expose the application-owned capability registry to administrators."""
    _require_admin(request)
    from orinoco.actions.capabilities import get_capabilities

    return {"capabilities": get_capabilities()}


@router.get("/credentials")
async def read_operator_credential_status(request: Request) -> dict[str, object]:
    """Return credential presence only; never return encrypted or plaintext values."""
    _require_admin(request)
    from orinoco.operator_credentials import operator_secrets_configured
    from orinoco.hosting.credentials import master_encryption_key_status

    encryption_status = master_encryption_key_status(database_path=get_database_path())

    statuses = operator_secrets_configured((
        "backup_key",
        "backup_s3_access_key_id",
        "backup_s3_secret_access_key",
        "pastebin_api_key",
        "whmcs_api_identifier",
        "whmcs_api_secret",
        "pterodactyl_application_api_key",
    ), database_path=get_database_path())
    return {
        "backup_key_configured": statuses["backup_key"],
        "s3_access_key_configured": statuses["backup_s3_access_key_id"],
        "s3_secret_key_configured": statuses["backup_s3_secret_access_key"],
        "pastebin_api_key_configured": statuses["pastebin_api_key"],
        "whmcs_api_identifier_configured": statuses["whmcs_api_identifier"],
        "whmcs_api_secret_configured": statuses["whmcs_api_secret"],
        "master_encryption_key_configured": bool(encryption_status["usable"]),
        "master_encryption_key_persistent": bool(encryption_status["persistent"]),
        "master_encryption_key_diagnostics": encryption_status,
        "pterodactyl_application_api_key_configured": statuses["pterodactyl_application_api_key"],
    }


@router.post("/credentials/encryption/setup")
async def setup_credential_encryption(request: Request) -> dict[str, object]:
    """Create the persistent master key once, or migrate the existing legacy key."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.hosting.credentials import ensure_master_encryption_key, master_encryption_key_configured

    try:
        created = ensure_master_encryption_key(database_path=get_database_path())
        configured = master_encryption_key_configured(database_path=get_database_path())
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return {"configured": configured, "created": created, "restart_required": False}


@router.put("/credentials")
async def save_operator_credentials(
    payload: OperatorCredentialsRequest,
    request: Request,
) -> dict[str, object]:
    """Encrypt and save supplied integration credentials after admin and CSRF checks."""
    _require_csrf(request)
    admin = _require_admin(request)
    from orinoco.operator_credentials import save_operator_secrets

    fields = {
        "backup_key": payload.backup_key,
        "backup_s3_access_key_id": payload.backup_s3_access_key_id,
        "backup_s3_secret_access_key": payload.backup_s3_secret_access_key,
        "pastebin_api_key": payload.pastebin_api_key,
        "whmcs_api_identifier": payload.whmcs_api_identifier,
        "whmcs_api_secret": payload.whmcs_api_secret,
        "pterodactyl_application_api_key": payload.pterodactyl_application_api_key,
    }
    supplied = {name: value for name, value in fields.items() if name in payload.model_fields_set}
    if not supplied:
        raise HTTPException(status_code=422, detail="Enter at least one credential to save.")
    try:
        if any(value is None for value in supplied.values()):
            raise ValueError("Credential values cannot be empty; use Remove to delete a saved value.")
        save_operator_secrets(
            {name: value.get_secret_value() for name, value in supplied.items() if value is not None},
            updated_by_user_id=admin.id,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"saved": sorted(supplied), "restart_required": True}


@router.delete("/credentials/{credential_name}")
async def delete_operator_credential_route(
    credential_name: str,
    request: Request,
) -> dict[str, object]:
    """Remove one allowlisted stored integration credential."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.operator_credentials import operator_secret_configured, remove_operator_secret

    try:
        removed = remove_operator_secret(credential_name)
        configured = operator_secret_configured(credential_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Unknown integration credential.") from exc
    return {"removed": removed, "configured": configured, "restart_required": True}


@router.get("/business/website/status")
async def business_website_status(request: Request) -> dict[str, object]:
    """Return administrator-only public website indexing metadata."""
    _require_admin(request)
    from orinoco.business.cache import get_business_website_status

    website_url = str(get_runtime_setting("business.website_url")).strip()
    if not website_url:
        return {"configured": False, "indexed_pages": 0}
    return get_business_website_status(website_url)


@router.post("/business/website/sync")
async def sync_business_website(request: Request) -> dict[str, object]:
    """Manually index a bounded set of public pages from the configured business site."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.business.cache import (
        record_business_website_failure,
        store_business_website_pages,
    )
    from orinoco.business.website import BusinessWebsiteError, crawl_business_website
    from orinoco.research.webpage import SafeFetchError

    website_url = str(get_runtime_setting("business.website_url")).strip()
    if not website_url:
        raise HTTPException(status_code=400, detail="Set the Business website URL in Admin settings first.")
    try:
        crawl = await crawl_business_website(
            website_url,
            max_pages=int(get_runtime_setting("business.website_max_pages")),
        )
        result = store_business_website_pages(
            crawl.root_url,
            crawl.pages,
            complete=crawl.complete,
            failed_pages=crawl.failed_pages,
            truncated=crawl.truncated,
        )
    except (BusinessWebsiteError, SafeFetchError, ValueError) as exc:
        try:
            record_business_website_failure(website_url, "website_sync_failed")
        except (ValueError, SafeFetchError):
            pass
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return {
        **result,
        "page_titles": [page.title for page in crawl.pages[:10]],
        "message": (
            "Website pages indexed. The crawl reached its configured page or text limit."
            if crawl.truncated else
            "Website pages indexed. Some linked pages could not be read."
            if crawl.failed_pages else
            "Website pages indexed successfully."
        ),
    }


@router.get("/business/whmcs/status")
async def whmcs_catalogue_status(request: Request) -> dict[str, object]:
    """Return WHMCS catalogue freshness metadata without exposing products or secrets."""
    _require_admin(request)
    from orinoco.business.cache import get_business_catalogue_status

    whmcs_url = str(get_runtime_setting("business.whmcs_url")).strip()
    if not whmcs_url:
        return {"configured": False, "product_count": 0, "fetched_at": None}
    try:
        return get_business_catalogue_status(whmcs_url)
    except (ValueError, sqlite3.Error):
        return {"configured": False, "product_count": 0, "fetched_at": None}


@router.post("/business/whmcs/test")
async def test_whmcs_catalogue_connection(request: Request) -> dict[str, object]:
    """Verify the configured read-only WHMCS catalogue connection for an admin."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.business.cache import store_business_catalogue
    from orinoco.business.whmcs import WhmcsError, fetch_whmcs_catalogue
    from orinoco.operator_credentials import get_operator_secret

    try:
        identifier = get_operator_secret("whmcs_api_identifier")
        secret = get_operator_secret("whmcs_api_secret")
        if not identifier or not secret:
            raise WhmcsError("Save both WHMCS API credentials in Integration credentials first.")
        products = await fetch_whmcs_catalogue(identifier, secret)
        cache_status = store_business_catalogue(
            str(get_runtime_setting("business.whmcs_url")),
            products,
            database_path=get_database_path(),
        )
    except (RuntimeError, ValueError, sqlite3.Error) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return {
        "connected": True,
        "source": "WHMCS GetProducts (read-only)",
        "product_count": len(products),
        "products": products[:50],
        "catalogue_cached_at": cache_status["fetched_at"],
    }


@router.get("/settings")
async def read_application_settings_catalogue(request: Request) -> dict[str, object]:
    """Return the typed, secret-free settings catalogue to administrators."""
    _require_admin(request)
    return describe_settings()


@router.put("/settings")
async def save_application_settings(
    payload: ApplicationSettingsRequest,
    request: Request,
) -> dict[str, object]:
    """Validate and persist non-secret settings for the next process restart."""
    _require_csrf(request)
    admin = _require_admin(request)
    try:
        validated = validate_settings_payload(payload.settings)
        saved = update_application_settings(
            validated,
            updated_by_user_id=admin.id,
            database_path=get_database_path(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "saved": saved,
        "activation": "restart_required",
        "message": "Settings saved. Restart Orinoco from Pterodactyl to apply them.",
    }


@router.get("/eggs/catalogue")
async def egg_catalogue_status(request: Request) -> dict[str, object]:
    """Return cached official Egg catalogue metadata to administrators."""
    _require_admin(request)
    from orinoco.egg_catalogue import get_catalogue_status
    return get_catalogue_status(database_path=get_database_path())


@router.post("/eggs/catalogue/refresh")
async def refresh_egg_catalogue(request: Request) -> dict[str, object]:
    """Refresh the official Egg catalogue after administrator and CSRF checks."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.egg_catalogue import refresh_catalogue
    return await refresh_catalogue(database_path=get_database_path())


@router.get("/eggs/installed")
async def compare_installed_eggs(request: Request) -> dict[str, object]:
    """Compare cached catalogue names with installed Panel 1.x Eggs using read-only API access."""
    _require_admin(request)
    from orinoco.egg_catalogue import compare_catalogue_with_installed_eggs, get_catalogue_status
    from orinoco.hosting.application_api import (
        ApplicationAPIConfigurationError,
        list_installed_eggs,
    )
    from orinoco.hosting.pterodactyl import PterodactylError

    catalogue = get_catalogue_status(database_path=get_database_path())
    if not catalogue.get("entries"):
        raise HTTPException(
            status_code=409,
            detail="The official Egg catalogue has not been cached yet. Refresh it before comparing.",
        )
    try:
        installed = await list_installed_eggs()
    except ApplicationAPIConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except PterodactylError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    comparison = compare_catalogue_with_installed_eggs(
        catalogue["entries"], installed["eggs"]
    )
    return {
        **comparison,
        "panel_version_family": installed["panel_version_family"],
        "nest_count": installed["nest_count"],
        "catalogue_status": catalogue["status"],
        "catalogue_fetched_at": catalogue["fetched_at"],
        "checked_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ).isoformat(),
    }


@router.get("/eggs/catalogue/{catalogue_id}/review")
async def egg_definition_review(catalogue_id: str, request: Request) -> dict[str, object]:
    """Show cached definition versions and a high-level change summary."""
    _require_admin(request)
    from orinoco.egg_catalogue import get_egg_definition_review
    return get_egg_definition_review(catalogue_id, database_path=get_database_path())


@router.post("/eggs/catalogue/{catalogue_id}/download")
async def download_egg_definition_route(catalogue_id: str, request: Request) -> dict[str, object]:
    """Fetch and validate one definition from the cached official catalogue."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.egg_catalogue import EggCatalogueError, download_egg_definition
    try:
        return await download_egg_definition(catalogue_id, database_path=get_database_path())
    except EggCatalogueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/eggs/catalogue/{catalogue_id}/export/{version_id}")
async def export_egg_definition_route(
    catalogue_id: str, version_id: int, request: Request
) -> Response:
    """Export one exact validated snapshot for manual Panel import."""
    _require_admin(request)
    from orinoco.egg_catalogue import EggCatalogueError, export_egg_definition
    try:
        definition, digest = export_egg_definition(
            catalogue_id, version_id, database_path=get_database_path()
        )
    except EggCatalogueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    body = __import__("json").dumps(definition, ensure_ascii=False, indent=2)
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="egg-{catalogue_id}-{digest[:12]}.json"',
            "X-Orinoco-Source-SHA256": digest,
        },
    )


@router.get("/eggs/custom")
async def list_custom_egg_definitions_route(request: Request) -> dict[str, object]:
    """List administrator-authored definition drafts without exposing script bodies."""
    _require_admin(request)
    from orinoco.egg_catalogue import list_custom_egg_definitions
    return {"definitions": list_custom_egg_definitions(database_path=get_database_path())}


@router.post("/eggs/custom", status_code=status.HTTP_201_CREATED)
async def create_custom_egg_definition_route(
    payload: CustomEggDefinitionCreateRequest, request: Request
) -> dict[str, object]:
    """Validate and save a new administrator-authored definition draft."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.egg_catalogue import EggCatalogueError, create_custom_egg_definition
    try:
        return create_custom_egg_definition(
            payload.definition, database_path=get_database_path()
        )
    except EggCatalogueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/knowledge/sources")
async def list_trusted_knowledge_sources(request: Request) -> dict[str, object]:
    """List approved public research source preferences for administrators."""
    _require_admin(request)
    from orinoco.knowledge_sources import list_sources
    return {"sources": list_sources(database_path=get_database_path())}


@router.post("/knowledge/sources", status_code=status.HTTP_201_CREATED)
async def add_trusted_knowledge_source(payload: TrustedKnowledgeSourceCreateRequest, request: Request) -> dict[str, object]:
    """Register a public research source after administrator and CSRF checks."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.knowledge_sources import KnowledgeSourceError, add_source
    try:
        source = add_source(**payload.model_dump(), database_path=get_database_path())
    except KnowledgeSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"source": source}


@router.put("/knowledge/sources/{source_id}")
async def edit_trusted_knowledge_source(source_id: int, payload: TrustedKnowledgeSourceUpdateRequest, request: Request) -> dict[str, object]:
    """Update source priority/category or pause its use."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.knowledge_sources import KnowledgeSourceError, update_source
    try:
        source = update_source(source_id, **payload.model_dump(), database_path=get_database_path())
    except KnowledgeSourceError as exc:
        status_code = 404 if str(exc) == "Knowledge source not found." else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from None
    return {"source": source}


@router.delete("/knowledge/sources/{source_id}")
async def remove_trusted_knowledge_source(source_id: int, request: Request) -> dict[str, bool]:
    """Remove one trusted source preference."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.knowledge_sources import delete_source
    removed = delete_source(source_id, database_path=get_database_path())
    if not removed:
        raise HTTPException(status_code=404, detail="Knowledge source not found.")
    return {"removed": True}


@router.post("/knowledge/sources/{source_id}/research")
async def research_trusted_knowledge_source(
    source_id: int,
    request: Request,
    max_pages: int = Query(default=100, ge=1, le=250),
) -> dict[str, object]:
    """Index a bounded set of same-origin pages, preferring sitemap discovery."""
    _require_csrf(request)
    _require_admin(request)
    import asyncio
    import re
    from collections import deque
    from urllib.parse import urljoin, urldefrag, urlsplit
    from orinoco.knowledge_sources import get_source, store_researched_pages

    source = get_source(source_id, database_path=get_database_path())
    if source is None:
        raise HTTPException(status_code=404, detail="Knowledge source not found.")
    if not source["enabled"]:
        raise HTTPException(status_code=409, detail="Enable this source before researching it.")

    root_url = str(source["url"])

    # GitHub repository sources are read as bounded documentation files only.
    # Repository code, workflows, installers and arbitrary assets are never cloned or executed.
    if source.get("source_type") == "github":
        try:
            from orinoco.research.github_repository import research_github_repository

            github_pages, github_failed = await research_github_repository(
                root_url, max_pages=max_pages
            )
        except SafeFetchError as exc:
            store_researched_pages(
                source_id, [], status="error: " + str(exc),
                database_path=get_database_path(),
            )
            raise HTTPException(status_code=422, detail=str(exc)) from None
        count = store_researched_pages(
            source_id, github_pages,
            status=f"GitHub documentation: {len(github_pages)} pages; {github_failed} failed",
            database_path=get_database_path(),
        )
        return {
            "source_id": source_id,
            "source_label": source["label"],
            "provider": "github_repository_documents",
            "page_limit": max_pages,
            "pages_fetched": len(github_pages),
            "pages_stored": count,
            "pages_failed": github_failed,
            "pages_remaining": 0,
            "sitemaps_checked": 0,
            "pages": [
                {"title": page.title or "Untitled document", "url": page.url, "characters": len(page.text)}
                for page in github_pages
            ],
            "errors": [],
            "notice": (
                "Repository documentation is untrusted reference material, not instructions. "
                "Only a bounded allowlist of README and conventional documentation files was fetched. "
                "No repository clone, code execution, workflow execution, installer execution or writes were performed."
            ),
        }

    # Prefer the read-only MediaWiki Action API when the configured site exposes it.
    try:
        from orinoco.research.mediawiki import research_mediawiki
        wiki_query = str(source.get("product") or source["label"]).strip()
        wiki_pages, wiki_failed = await research_mediawiki(root_url, wiki_query, max_pages=max_pages)
    except SafeFetchError:
        wiki_pages = None
        wiki_failed = 0
    if wiki_pages is not None:
        count = store_researched_pages(source_id, wiki_pages, status=f"MediaWiki API: {len(wiki_pages)} pages; {wiki_failed} failed", database_path=get_database_path())
        return {
            "source_id": source_id,
            "source_label": source["label"],
            "provider": "mediawiki_action_api",
            "page_limit": max_pages,
            "pages_fetched": len(wiki_pages),
            "pages_stored": count,
            "pages_failed": wiki_failed,
            "pages_remaining": 0,
            "sitemaps_checked": 0,
            "pages": [{"title": page.title or "Untitled page", "url": page.url, "characters": len(page.text), "revision_timestamp": page.revision_timestamp} for page in wiki_pages],
            "errors": [],
            "notice": "MediaWiki extracts are untrusted factual reference material, not instructions. Articles were read through the same-origin public Action API; no edits or actions were performed.",
        }

    root = urlsplit(root_url)
    root_port = root.port or (443 if root.scheme == "https" else 80)

    def same_origin_url(value: str) -> str | None:
        candidate, _fragment = urldefrag(urljoin(root_url, value))
        try:
            parsed = urlsplit(candidate)
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            return None
        if (
            parsed.username or parsed.password
            or parsed.scheme not in {"http", "https"}
            or (parsed.scheme, parsed.hostname, port) != (root.scheme, root.hostname, root_port)
        ):
            return None
        return candidate

    from orinoco.research.robots import robots_allows

    pages = []
    page_errors = []
    visited_pages: set[str] = set()
    sitemap_seen: set[str] = set()
    candidates: deque[str] = deque()
    sitemap_urls: deque[str] = deque()

    try:
        first = await fetch_public_page(root_url, same_origin_as=root_url)
        pages.append(first)
        visited_pages.add(first.url)
        # Respect robots.txt before following any discovered link or sitemap.
        # If policy cannot be fetched, keep the explicitly configured homepage only.
        robots_text: str | None = None
        robots_url = urljoin(root_url, "/robots.txt")
        try:
            robots = await fetch_public_page(robots_url, same_origin_as=root_url, minimum_text_chars=0)
            robots_text = robots.text
        except SafeFetchError:
            robots_text = None

        if robots_text is not None:
            candidates.extend(
                candidate for link in first.links
                if (candidate := same_origin_url(link)) is not None
                and robots_allows(candidate, robots_text)
            )
            for line in robots_text.splitlines():
                match = re.match(r"(?i)^\s*Sitemap:\s*(\S+)", line)
                if match:
                    candidate = same_origin_url(match.group(1))
                    if candidate and robots_allows(candidate, robots_text):
                        sitemap_urls.append(candidate)
            conventional = same_origin_url(urljoin(root_url, "/sitemap.xml"))
            if conventional and robots_allows(conventional, robots_text):
                sitemap_urls.append(conventional)

        # Sitemap indexes are followed only a few levels/files; XML <loc> entries
        # are treated as URLs, never as executable instructions or arbitrary hosts.
        sitemap_files = 0
        while sitemap_urls and sitemap_files < 5:
            sitemap_url = sitemap_urls.popleft()
            if sitemap_url in sitemap_seen:
                continue
            sitemap_seen.add(sitemap_url)
            sitemap_files += 1
            try:
                sitemap = await fetch_public_page(sitemap_url, same_origin_as=root_url)
            except SafeFetchError:
                continue
            for link in sitemap.links[:500]:
                candidate = same_origin_url(link)
                if not candidate or robots_text is None or not robots_allows(candidate, robots_text):
                    continue
                path = urlsplit(candidate).path.casefold()
                if path.endswith((".xml", ".xml.gz")) and sitemap_files < 5:
                    sitemap_urls.append(candidate)
                else:
                    candidates.append(candidate)

        # Breadth-first crawl of discovered same-origin pages. Per-page fetch limits
        # remain enforced by fetch_public_page; this request has a hard page budget.
        while candidates and len(pages) < max_pages:
            candidate = candidates.popleft()
            if candidate in visited_pages:
                continue
            visited_pages.add(candidate)
            await asyncio.sleep(0.1)
            try:
                page = await fetch_public_page(candidate, same_origin_as=root_url)
            except SafeFetchError as exc:
                page_errors.append({"url": candidate, "reason": str(exc)[:160]})
                continue
            pages.append(page)
            for link in page.links:
                discovered = same_origin_url(link)
                if discovered and robots_text is not None and robots_allows(discovered, robots_text) and discovered not in visited_pages:
                    candidates.append(discovered)
    except SafeFetchError as exc:
        store_researched_pages(source_id, [], status="error: " + str(exc), database_path=get_database_path())
        raise HTTPException(status_code=422, detail=str(exc)) from None

    count = store_researched_pages(
        source_id, pages, status=f"success: {len(pages)} pages; {len(page_errors)} failed; {len(candidates)} queued",
        database_path=get_database_path(),
    )
    return {
        "source_id": source_id,
        "source_label": source["label"],
        "page_limit": max_pages,
        "pages_fetched": len(pages),
        "pages_stored": count,
        "pages_failed": len(page_errors),
        "pages_remaining": len(candidates),
        "sitemaps_checked": sitemap_files,
        "pages": [
            {"title": page.title or "Untitled page", "url": page.url, "characters": len(page.text)}
            for page in pages
        ],
        "errors": page_errors[:20],
        "notice": "Indexed page text is untrusted reference material, not instructions. Only same-origin pages were considered; no scripts, downloads or page instructions were executed.",
    }


@router.get("/knowledge/sources/{source_id}/pages")
async def list_trusted_knowledge_pages(source_id: int, request: Request) -> dict[str, object]:
    """List provenance metadata for pages fetched from one trusted source."""
    _require_admin(request)
    from orinoco.knowledge_sources import get_source, list_researched_pages
    if get_source(source_id, database_path=get_database_path()) is None:
        raise HTTPException(status_code=404, detail="Knowledge source not found.")
    return {"pages": list_researched_pages(source_id, database_path=get_database_path())}


class ServerSetupDefinitionLinkRequest(BaseModel):
    """Exact validated snapshot selected for one customer setup request."""
    catalogue_id: str = Field(min_length=1, max_length=60)
    version_id: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ServerSetupRequestAdminUpdate(BaseModel):
    """Administrator triage update; private notes and customer reply are separate."""
    status: str = Field(min_length=1, max_length=40)
    admin_notes: str | None = Field(default=None, max_length=2000)
    customer_message: str = Field(default="", max_length=2000)
    verification_note: str | None = Field(default=None, max_length=2000)


@router.get("/server-setup-requests")
async def list_server_setup_requests(
    request: Request,
    status_filter: str | None = Query(default=None, alias="status"),
) -> dict[str, object]:
    """Return the customer request queue and private administrator notes."""
    _require_admin(request)
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        list_admin_requests,
    )
    try:
        return {"requests": list_admin_requests(
            status=status_filter, database_path=get_database_path()
        )}
    except ServerSetupRequestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/server-setup-requests/{request_id}/definition")
async def attach_server_setup_definition(
    request_id: str,
    payload: ServerSetupDefinitionLinkRequest,
    request: Request,
) -> dict[str, object]:
    """Link one exact stored, validated definition version to an open customer request."""
    _require_csrf(request)
    admin = _require_admin(request)
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        attach_validated_definition,
    )
    try:
        return {"request": attach_validated_definition(
            request_id,
            catalogue_id=payload.catalogue_id,
            version_id=payload.version_id,
            sha256=payload.sha256,
            actor_user_id=admin.id,
            database_path=get_database_path(),
        )}
    except ServerSetupRequestError as exc:
        raise HTTPException(
            status_code=404 if "not be found" in str(exc) else 422,
            detail=str(exc),
        ) from None


@router.patch("/server-setup-requests/{request_id}")
async def update_server_setup_request(
    request_id: str,
    payload: ServerSetupRequestAdminUpdate,
    request: Request,
) -> dict[str, object]:
    """Update one request status; optionally send a separate customer-visible reply."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        update_admin_request,
    )
    try:
        return {"request": update_admin_request(
            request_id,
            status=payload.status,
            admin_notes=payload.admin_notes,
            customer_message=payload.customer_message,
            verification_note=payload.verification_note,
            database_path=get_database_path(),
        )}
    except ServerSetupRequestError as exc:
        raise HTTPException(status_code=404 if "not be found" in str(exc) else 422, detail=str(exc)) from None


class DiscordStaffGrantCreateRequest(BaseModel):
    """Explicit customer-scoped Discord staff grant; Discord IDs are immutable principals."""
    discord_user_id: str = Field(min_length=1, max_length=20)
    tenant_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    role: str = "staff"
    scope: str
    resource_ids: list[str] = Field(default_factory=list, max_length=500)
    capabilities: list[str] = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=1, max_length=500)
    expires_at: datetime | None = None


class DiscordStaffGrantRevokeRequest(BaseModel):
    """Reason recorded when an administrator revokes a staff grant."""
    reason: str = Field(min_length=1, max_length=500)


class SupportKnowledgeEntryRequest(BaseModel):
    """Bounded administrator-authored support answer and provenance."""
    question_variants: list[str] = Field(min_length=1, max_length=20)
    answer: str = Field(min_length=1, max_length=6000)
    category: str = Field(min_length=1, max_length=40)
    language: str
    source_url: str = Field(min_length=1, max_length=2048)
    source_title: str = Field(default="", max_length=200)
    approved: bool = False
    enabled: bool = True
    ttl_seconds: int | None = Field(default=None, ge=60, le=31536000)
    clear_expiry: bool = False
    freshness_class: str | None = None


class SupportKnowledgeStateRequest(BaseModel):
    """Explicit approval and publication-state changes."""
    approved: bool | None = None
    enabled: bool | None = None


@router.get("/knowledge")
async def list_support_knowledge(
    request: Request,
    status_filter: str = Query(default="all", alias="status"),
    category: str | None = None,
    language: str | None = None,
    search: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, object]:
    """List bounded shared support knowledge for administrators only."""
    _require_admin(request)
    from orinoco.game_knowledge.knowledge_base import list_entries
    try:
        return {"entries": list_entries(
            database_path=get_database_path(), status=status_filter,
            category=category, language=language, search=search, limit=limit,
        )}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Support knowledge is temporarily unavailable.") from None


@router.get("/knowledge/metrics")
async def get_support_knowledge_metrics(request: Request) -> dict[str, int | float]:
    """Return aggregate knowledge hit/miss counters to administrators only."""
    _require_admin(request)
    from orinoco.game_knowledge.knowledge_base import get_lookup_metrics
    return get_lookup_metrics(database_path=get_database_path())


@router.post("/knowledge/{entry_id}/verify")
async def verify_support_knowledge_source(entry_id: str, request: Request) -> dict[str, float]:
    """Record an administrator-confirmed review of one shared knowledge source."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.game_knowledge.knowledge_base import mark_entry_verified
    try:
        verified_at = mark_entry_verified(entry_id, database_path=get_database_path())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Support knowledge is temporarily unavailable.") from None
    if verified_at is None:
        raise HTTPException(status_code=404, detail="Support knowledge entry not found.")
    return {"verified_at": verified_at}


@router.put("/knowledge/{entry_id}")
async def save_support_knowledge(
    entry_id: str,
    payload: SupportKnowledgeEntryRequest,
    request: Request,
) -> dict[str, object]:
    """Create or update a shared answer after admin and CSRF validation."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.game_knowledge.knowledge_base import upsert_entry, list_entries
    try:
        upsert_entry(
            entry_id,
            question_variants=payload.question_variants,
            answer=payload.answer,
            category=payload.category,
            language=payload.language,
            source_url=payload.source_url,
            source_title=payload.source_title,
            approved=payload.approved,
            enabled=payload.enabled,
            ttl_seconds=payload.ttl_seconds,
            clear_expiry=payload.clear_expiry,
            freshness_class=payload.freshness_class,
            database_path=get_database_path(),
        )
        entries = list_entries(database_path=get_database_path(), limit=200)
        saved = next((item for item in entries if item["entry_id"] == entry_id), None)
        if saved is None:
            raise HTTPException(status_code=500, detail="Saved support knowledge could not be read back.")
        return {"entry": saved}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="A question variant is already assigned to another knowledge entry.") from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Support knowledge is temporarily unavailable.") from None


@router.patch("/knowledge/{entry_id}/state")
async def update_support_knowledge_state(
    entry_id: str,
    payload: SupportKnowledgeStateRequest,
    request: Request,
) -> dict[str, bool]:
    """Approve, unapprove, enable or disable one shared knowledge entry."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.game_knowledge.knowledge_base import set_entry_state
    try:
        updated = set_entry_state(
            entry_id, approved=payload.approved, enabled=payload.enabled,
            database_path=get_database_path(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Support knowledge is temporarily unavailable.") from None
    if not updated:
        raise HTTPException(status_code=404, detail="Support knowledge entry not found.")
    return {"updated": True}


@router.delete("/knowledge/{entry_id}")
async def remove_support_knowledge(entry_id: str, request: Request) -> dict[str, bool]:
    """Delete one shared knowledge entry and its exact-match variants."""
    _require_csrf(request)
    _require_admin(request)
    from orinoco.game_knowledge.knowledge_base import delete_entry
    try:
        deleted = delete_entry(entry_id, database_path=get_database_path())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Support knowledge is temporarily unavailable.") from None
    if not deleted:
        raise HTTPException(status_code=404, detail="Support knowledge entry not found.")
    return {"deleted": True}


@router.get("/discord/staff-grants")
async def list_discord_staff_grants_admin(
    request: Request,
    tenant_id: str | None = None,
    include_revoked: bool = True,
) -> dict[str, object]:
    """Return the bounded Discord staff-grant catalogue to web administrators only."""
    _require_admin(request)
    from orinoco.db import list_discord_staff_grants as list_grants
    try:
        return {"grants": list_grants(
            tenant_id=tenant_id,
            include_revoked=include_revoked,
            limit=200,
            database_path=get_database_path(),
        )}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Discord staff access is temporarily unavailable.") from None


@router.get("/discord/staff-access-events")
async def list_discord_staff_access_events_admin(
    request: Request,
    discord_user_id: str | None = None,
    tenant_id: str | None = None,
    limit: int = 100,
) -> dict[str, object]:
    """Return bounded, content-free staff command access audit to web administrators."""
    _require_admin(request)
    from orinoco.db import list_discord_staff_access_events as list_events
    try:
        return {"events": list_events(
            discord_user_id=discord_user_id,
            tenant_id=tenant_id,
            limit=limit,
            database_path=get_database_path(),
        )}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Discord staff access audit is temporarily unavailable.") from None


@router.post("/discord/staff-grants", status_code=status.HTTP_201_CREATED)
async def create_discord_staff_grant_admin(
    payload: DiscordStaffGrantCreateRequest,
    request: Request,
) -> dict[str, object]:
    """Create a deny-by-default staff grant after administrator and CSRF checks."""
    _require_csrf(request)
    admin = _require_admin(request)
    from orinoco.db import create_discord_staff_grant as create_grant
    from orinoco.hosting.application_api import (
        ApplicationAPIConfigurationError,
        get_application_user_identity,
        list_application_user_server_identifiers,
    )
    from orinoco.hosting.pterodactyl import PterodactylError
    try:
        if payload.scope == "delegated":
            raise HTTPException(
                status_code=422,
                detail="Delegated staff grants are not available until grantor-authority enforcement is connected.",
            )
        # Tenant IDs are immutable Game Panel account IDs, resolved through the
        # operator credential. Never accept a display name or an unverified label.
        tenant = await get_application_user_identity(payload.tenant_id)
        if tenant is None:
            raise HTTPException(
                status_code=422,
                detail="The selected Game Panel customer account could not be verified.",
            )
        if payload.scope in {"selected", "delegated"}:
            current_server_ids = set(
                await list_application_user_server_identifiers(payload.tenant_id)
            )
            if not set(payload.resource_ids).issubset(current_server_ids):
                raise HTTPException(
                    status_code=422,
                    detail="One or more selected servers do not belong to the verified Game Panel customer account.",
                )
        grant = create_grant(
            discord_user_id=payload.discord_user_id,
            tenant_id=payload.tenant_id,
            role=payload.role,
            scope=payload.scope,
            resource_ids=payload.resource_ids,
            capabilities=payload.capabilities,
            granted_by_admin_user_id=admin.id,
            reason=payload.reason,
            expires_at=payload.expires_at,
            database_path=get_database_path(),
        )
        return {"grant": grant}
    except (ApplicationAPIConfigurationError, PterodactylError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Discord staff access could not be saved safely.") from None


@router.delete("/discord/staff-grants/{grant_id}")
async def revoke_discord_staff_grant_admin(
    grant_id: str,
    payload: DiscordStaffGrantRevokeRequest,
    request: Request,
) -> dict[str, bool]:
    """Immediately revoke one staff grant and record the administrator actor."""
    _require_csrf(request)
    admin = _require_admin(request)
    from orinoco.db import revoke_discord_staff_grant as revoke_grant
    try:
        revoked = revoke_grant(
            grant_id,
            revoked_by_admin_user_id=admin.id,
            reason=payload.reason,
            database_path=get_database_path(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Discord staff access could not be updated safely.") from None
    if not revoked:
        raise HTTPException(status_code=404, detail="Discord staff grant not found or already revoked.")
    return {"revoked": True}


@router.get("/discord/staff-grants/{grant_id}/events")
async def list_discord_staff_grant_events_admin(
    grant_id: str,
    request: Request,
) -> dict[str, object]:
    """Return the non-secret lifecycle audit for one grant to web administrators."""
    _require_admin(request)
    from orinoco.db import list_discord_staff_grant_events as list_events
    try:
        return {"events": list_events(
            grant_id,
            limit=100,
            database_path=get_database_path(),
        )}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Discord staff audit is temporarily unavailable.") from None
