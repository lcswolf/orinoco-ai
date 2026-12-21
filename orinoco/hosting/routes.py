"""Customer-owned Pterodactyl Client API connection and read-only routes."""

from __future__ import annotations

import hmac
import os
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr

from orinoco.auth.sessions import get_session_user
from orinoco.game_servers.contracts import ServerReference
from orinoco.hosting.minecraft_resolver import (
    build_pterodactyl_minecraft_endpoint_resolver,
    build_pterodactyl_game_server_endpoint_resolver,
)
from orinoco.db import (
    delete_hosting_client_credential,
    get_database_path,
    get_hosting_client_credential,
    save_hosting_client_credential,
    enable_hosting_monitoring_subscription,
    list_hosting_monitoring_subscriptions,
    disable_hosting_monitoring_subscription,
    acquire_hosting_monitoring_capacity_lease,
    release_hosting_monitoring_capacity_lease,
    update_hosting_monitoring_provider_state,
    set_hosting_monitoring_notifications,
    list_hosting_monitoring_notifications,
    mark_hosting_monitoring_notification_read,
)
from orinoco.hosting.credentials import decrypt_client_token, encrypt_client_token
from orinoco.hosting.adaptive_monitoring import ApprovalActor
from orinoco.hosting.adaptive_monitoring_store import (
    create_persisted_diagnostic_approval,
    get_active_diagnostic_approval,
    revoke_diagnostic_approval,
    list_diagnostic_approvals,
)
from orinoco.runtime_settings import get_runtime_setting
from orinoco.hosting.pterodactyl import (
    PterodactylError,
    PterodactylRateLimitError,
    configured_panel_origin,
    get_server_allocations,
    get_server_resources,
    list_accessible_servers,
    validate_client_key,
)

router = APIRouter(prefix="/api/hosting", tags=["hosting-support"])


def hosting_support_enabled() -> bool:
    return bool(get_runtime_setting("modules.hosting_support"))


def hosting_monitoring_enabled() -> bool:
    return hosting_support_enabled() and bool(get_runtime_setting("modules.hosting_monitoring"))


def _require_csrf(request: Request) -> None:
    expected = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token")
    if not isinstance(expected, str) or not isinstance(supplied, str) or not hmac.compare_digest(expected, supplied):
        raise HTTPException(status_code=403, detail="Refresh the page and try again.")


class EndpointApprovalRequest(BaseModel):
    """One exact allocation candidate selected from the customer's current server details."""
    allocation_ip: str = Field(min_length=2, max_length=64)
    allocation_port: int = Field(ge=1, le=65535, strict=True)


class ConnectRequest(BaseModel):
    client_api_key: SecretStr = Field(min_length=20, max_length=512)


class MonitoringNotificationsRequest(BaseModel):
    enabled: bool = Field(strict=True)


class MonitoringOptInRequest(BaseModel):
    interval_seconds: int | None = Field(default=None, strict=True)


class DiagnosticApprovalRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    categories: list[str] = Field(min_length=1, max_length=6)
    duration_seconds: int = Field(default=86400, ge=60, le=604800, strict=True)


@router.get("/actions")
async def customer_hosting_action_history(
    request: Request,
    limit: int = 30,
) -> dict[str, object]:
    """Return only the signed-in customer's own action audit events."""
    user = get_session_user(request)
    if isinstance(limit, bool) or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="Action history limit must be between 1 and 100.")
    from orinoco.actions.audit import list_action_events
    from orinoco.hosting.power_actions import reconcile_customer_power_action_history

    reconcile_customer_power_action_history(user.id, database_path=get_database_path())
    events = list_action_events(
        actor_user_id=user.id,
        limit=limit,
        database_path=get_database_path(),
    )
    customer_fields = (
        "action_ref", "server_identifier", "operation", "source", "status",
        "confirmation_state", "result_summary", "error_code",
        "verification_status", "created_at",
    )
    return {
        "events": [
            {field: event.get(field) for field in customer_fields}
            for event in events
        ]
    }


@router.get("/status")
async def hosting_status(request: Request) -> dict[str, object]:
    user = get_session_user(request)
    return {
        "enabled": hosting_support_enabled(),
        "connected": get_hosting_client_credential(user.id, database_path=get_database_path()) is not None,
        "game_server_status_enabled": bool(get_runtime_setting("modules.game_server_status")),
        "monitoring_enabled": hosting_monitoring_enabled(),
        "monitoring_default_interval_seconds": int(get_runtime_setting("hosting.monitoring_interval_seconds")),
    }


@router.post("/connect")
async def connect_pterodactyl(payload: ConnectRequest, request: Request) -> dict[str, bool]:
    """Retired: customer Panel credentials are collected only through private Discord linking."""
    _require_csrf(request)
    get_session_user(request)
    raise HTTPException(status_code=410, detail="Cymru Hosting Game Panel accounts are linked in a private Discord DM with /link.")


@router.get("/servers")
async def hosting_servers(request: Request) -> dict[str, object]:
    user = get_session_user(request)
    if not hosting_support_enabled():
        raise HTTPException(status_code=503, detail="Hosting Support is not enabled by the operator.")
    record = get_hosting_client_credential(user.id, database_path=get_database_path())
    if record is None:
        raise HTTPException(status_code=409, detail="Connect your Cymru Hosting Game Panel account first.")
    try:
        token = decrypt_client_token(record["encrypted_token"])
        origin = configured_panel_origin()
        if origin != record["panel_origin"]:
            raise RuntimeError("The Game Panel connection details have changed. Please reconnect your account.")
        servers = await list_accessible_servers(origin, token)
    except (PterodactylError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return {"servers": servers}


@router.get("/monitoring")
async def hosting_monitoring_status(request: Request) -> dict[str, object]:
    """Return the signed-in customer's own explicit monitoring subscriptions."""
    user = get_session_user(request)
    return {
        "enabled": hosting_monitoring_enabled(),
        "subscriptions": list_hosting_monitoring_subscriptions(
            user.id, database_path=get_database_path()
        ),
    }


@router.get("/monitoring/notifications")
async def hosting_monitoring_notifications(
    request: Request,
    limit: int = 30,
) -> dict[str, object]:
    """Return only this signed-in customer's private hosting inbox alerts."""
    user = get_session_user(request)
    if isinstance(limit, bool) or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="Notification limit must be between 1 and 100.")
    notifications = list_hosting_monitoring_notifications(
        user.id, limit=limit, database_path=get_database_path()
    )
    return {
        "notifications": notifications,
        "unread_count": sum(1 for item in notifications if item["read_at"] is None),
    }


@router.post("/monitoring/notifications/{notification_id}/read")
async def mark_hosting_monitoring_notification(
    notification_id: int,
    request: Request,
) -> dict[str, bool]:
    """Mark one private alert read without allowing cross-account access."""
    _require_csrf(request)
    user = get_session_user(request)
    if notification_id <= 0:
        raise HTTPException(status_code=404, detail="That notification was not found.")
    if not mark_hosting_monitoring_notification_read(
        user.id, notification_id, database_path=get_database_path()
    ):
        raise HTTPException(status_code=404, detail="That notification was not found.")
    return {"read": True}


@router.put("/monitoring/{identifier}/notifications")
async def update_hosting_monitoring_notifications(
    identifier: str,
    payload: MonitoringNotificationsRequest,
    request: Request,
) -> dict[str, bool]:
    """Allow private inbox alerts only for a server the customer is monitoring."""
    _require_csrf(request)
    user = get_session_user(request)
    if not identifier.isascii() or not identifier.isalnum() or not 1 <= len(identifier) <= 64:
        raise HTTPException(status_code=422, detail="That server identifier is invalid.")
    if not set_hosting_monitoring_notifications(
        user.id, identifier, payload.enabled, database_path=get_database_path()
    ):
        raise HTTPException(status_code=409, detail="Opt in to monitoring for this server first.")
    return {"enabled": payload.enabled}


@router.put("/monitoring/{identifier}")
async def opt_in_hosting_monitoring(
    identifier: str,
    payload: MonitoringOptInRequest,
    request: Request,
) -> dict[str, object]:
    """Opt one freshly verified customer-owned server into read-only monitoring."""
    _require_csrf(request)
    user = get_session_user(request)
    if not hosting_monitoring_enabled():
        raise HTTPException(status_code=503, detail="Proactive hosting monitoring is disabled by the operator.")
    interval_seconds = (
        int(get_runtime_setting("hosting.monitoring_interval_seconds"))
        if payload.interval_seconds is None
        else payload.interval_seconds
    )
    if interval_seconds not in {600, 900, 1200, 1800}:
        raise HTTPException(status_code=422, detail="Choose a 10, 15, 20 or 30 minute interval.")
    record = get_hosting_client_credential(user.id, database_path=get_database_path())
    if record is None:
        raise HTTPException(status_code=409, detail="Connect your Cymru Hosting Game Panel account first.")
    try:
        token = decrypt_client_token(record["encrypted_token"])
        origin = configured_panel_origin()
        if origin != record["panel_origin"]:
            raise RuntimeError("The Game Panel connection details have changed. Please reconnect your account.")
        servers = await list_accessible_servers(origin, token)
    except (PterodactylError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    matches = [server for server in servers if server.get("identifier") == identifier]
    latest = get_hosting_client_credential(user.id, database_path=get_database_path())
    if (
        len(matches) != 1
        or latest is None
        or latest["panel_origin"] != record["panel_origin"]
        or latest["encrypted_token"] != record["encrypted_token"]
    ):
        raise HTTPException(status_code=404, detail="That server is not available to this account.")
    try:
        subscription = enable_hosting_monitoring_subscription(
            user.id,
            identifier,
            str(matches[0].get("name", "")),
            interval_seconds=interval_seconds,
            database_path=get_database_path(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"subscription": subscription, "message": "Monitoring opt-in saved. Checks will begin on the next scheduler release."}


@router.get("/monitoring/{identifier}/diagnostics/approval")
async def read_diagnostic_approval(identifier: str, request: Request) -> dict[str, object]:
    """Return the signed-in customer's own active enhanced-diagnostics approval."""
    user = get_session_user(request)
    approval = get_active_diagnostic_approval(
        tenant_id=user.id, server_identifier=identifier, database_path=get_database_path()
    )
    if approval is None:
        return {"approval": None}
    return {
        "approval": {
            "approval_id": approval.approval_id,
            "server_identifier": approval.server_identifier,
            "reason": approval.reason,
            "categories": sorted(approval.categories),
            "approved_at": approval.approved_at.isoformat(),
            "expires_at": approval.expires_at.isoformat(),
        }
    }


@router.post("/monitoring/{identifier}/diagnostics/approval", status_code=201)
async def approve_enhanced_diagnostics(
    identifier: str,
    payload: DiagnosticApprovalRequest,
    request: Request,
) -> dict[str, object]:
    """Record explicit owner consent for bounded future diagnostics on one owned server."""
    _require_csrf(request)
    user = get_session_user(request)
    if not hosting_support_enabled():
        raise HTTPException(status_code=503, detail="Hosting Support is not enabled by the operator.")
    if not identifier.isascii() or not identifier.isalnum() or not 1 <= len(identifier) <= 64:
        raise HTTPException(status_code=422, detail="That server identifier is invalid.")
    record = get_hosting_client_credential(user.id, database_path=get_database_path())
    if record is None:
        raise HTTPException(status_code=409, detail="Connect your Cymru Hosting Game Panel account first.")
    try:
        token = decrypt_client_token(record["encrypted_token"])
        origin = configured_panel_origin()
        if origin != record["panel_origin"]:
            raise RuntimeError("The Game Panel connection details have changed. Please reconnect your account.")
        servers = await list_accessible_servers(origin, token)
    except (PterodactylError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    matches = [server for server in servers if server.get("identifier") == identifier]
    latest = get_hosting_client_credential(user.id, database_path=get_database_path())
    if (
        len(matches) != 1 or latest is None
        or latest["panel_origin"] != record["panel_origin"]
        or latest["encrypted_token"] != record["encrypted_token"]
    ):
        raise HTTPException(status_code=404, detail="That server is not available to this account.")
    # A Client API key may belong to a sub-user with access to this server.
    # Visibility is not sufficient for an owner-consent action.
    if matches[0].get("is_server_owner") is not True:
        raise HTTPException(
            status_code=403,
            detail="Only the Game Panel server owner can approve enhanced diagnostics.",
        )
    try:
        approval = create_persisted_diagnostic_approval(
            tenant_id=user.id,
            approver_user_id=user.id,
            actor=ApprovalActor.OWNER,
            server_identifier=identifier,
            reason=payload.reason,
            categories=set(payload.categories),
            duration=timedelta(seconds=payload.duration_seconds),
            expected_panel_origin=str(record["panel_origin"]),
            expected_encrypted_token=str(record["encrypted_token"]),
            customer_consent_required=True,
            database_path=get_database_path(),
        )
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {
        "approval": {
            "approval_id": approval.approval_id,
            "server_identifier": approval.server_identifier,
            "categories": sorted(approval.categories),
            "approved_at": approval.approved_at.isoformat(),
            "expires_at": approval.expires_at.isoformat(),
        },
        "collection_enabled": False,
        "message": "Consent saved. Enhanced collection is not active until the operator enables the reviewed diagnostic workflow.",
    }


@router.delete("/monitoring/{identifier}/diagnostics/approval/{approval_id}")
async def revoke_own_diagnostic_approval(
    identifier: str, approval_id: str, request: Request
) -> dict[str, bool]:
    """Let the customer owner revoke their own enhanced-diagnostics approval."""
    _require_csrf(request)
    user = get_session_user(request)
    approval = get_active_diagnostic_approval(
        tenant_id=user.id, server_identifier=identifier, database_path=get_database_path()
    )
    if approval is None or approval.approval_id != approval_id:
        raise HTTPException(status_code=404, detail="That diagnostic approval was not found.")
    revoked = revoke_diagnostic_approval(
        approval_id=approval_id, requester_user_id=user.id, database_path=get_database_path()
    )
    return {"revoked": revoked}


@router.delete("/monitoring/{identifier}")
async def opt_out_hosting_monitoring(identifier: str, request: Request) -> dict[str, bool]:
    """Revoke consent immediately, including while the monitoring module is disabled."""
    _require_csrf(request)
    user = get_session_user(request)
    try:
        disabled = disable_hosting_monitoring_subscription(
            user.id, identifier, database_path=get_database_path()
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"disabled": disabled}


@router.get("/servers/{identifier}/allocations")
async def hosting_server_allocations(identifier: str, request: Request) -> dict[str, object]:
    """List only public IP allocations from a server freshly verified in this account."""
    user = get_session_user(request)
    if not hosting_support_enabled():
        raise HTTPException(status_code=503, detail="Hosting Support is not enabled by the operator.")
    record = get_hosting_client_credential(user.id, database_path=get_database_path())
    if record is None:
        raise HTTPException(status_code=409, detail="Connect your Cymru Hosting Game Panel account first.")
    try:
        token = decrypt_client_token(record["encrypted_token"])
        origin = configured_panel_origin()
        if origin != record["panel_origin"]:
            raise RuntimeError("The Game Panel connection details have changed. Please reconnect your account.")
        servers = await list_accessible_servers(origin, token)
        if sum(1 for server in servers if server.get("identifier") == identifier) != 1:
            raise HTTPException(status_code=404, detail="That server is not available to this account.")
        allocations = await get_server_allocations(origin, token, identifier)
    except HTTPException:
        raise
    except (PterodactylError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None

    # Recheck account ownership/credential after the provider round-trip.
    latest = get_hosting_client_credential(user.id, database_path=get_database_path())
    try:
        current_origin = configured_panel_origin()
    except RuntimeError:
        current_origin = None
    if (
        latest is None
        or latest["panel_origin"] != record["panel_origin"]
        or latest["encrypted_token"] != record["encrypted_token"]
        or current_origin != origin
    ):
        raise HTTPException(status_code=409, detail="The Game Panel connection changed. Please retry.")
    import ipaddress
    public_allocations = []
    for item in allocations:
        try:
            address = ipaddress.ip_address(item["ip"])
        except (KeyError, ValueError, TypeError):
            continue
        if address.is_global:
            public_allocations.append(item)
    return {"allocations": public_allocations[:32]}


@router.get("/servers/{identifier}/resources")
async def hosting_server_resources(identifier: str, request: Request) -> dict[str, object]:
    """Return live read-only telemetry through the shared Panel capacity budget."""
    user = get_session_user(request)
    if not hosting_support_enabled():
        raise HTTPException(status_code=503, detail="Hosting Support is not enabled by the hosting operator.")
    record = get_hosting_client_credential(user.id, database_path=get_database_path())
    if record is None:
        raise HTTPException(status_code=409, detail="Connect your Cymru Hosting Game Panel account first.")
    if not identifier.isascii() or not identifier.isalnum() or not 1 <= len(identifier) <= 64:
        raise HTTPException(status_code=422, detail="That server identifier is invalid.")

    # User-triggered refreshes share the global Panel budget even when
    # proactive monitoring is disabled. This also enforces provider Retry-After
    # backoff for manual refreshes without requiring monitoring consent/module opt-in.
    capacity_token = acquire_hosting_monitoring_capacity_lease(
        user.id,
        identifier,
        max_concurrency=int(get_runtime_setting("hosting.monitoring_max_concurrency")),
        lease_seconds=120,
        database_path=get_database_path(),
    )
    if capacity_token is None:
        raise HTTPException(
            status_code=429,
            detail="Hosting checks are at capacity or the Panel has asked Orinoco to pause. Please retry shortly.",
            headers={"Retry-After": "5"},
        )
    try:
        token = decrypt_client_token(record["encrypted_token"])
        origin = configured_panel_origin()
        if origin != record["panel_origin"]:
            raise RuntimeError("The Game Panel connection details have changed. Please reconnect your account.")
        # Never trust an identifier supplied by a user or model: resolve the
        # accessible server list again immediately before requesting telemetry.
        servers = await list_accessible_servers(origin, token)
        if not any(server.get("identifier") == identifier for server in servers):
            raise HTTPException(status_code=404, detail="That server is not available to this account.")
        latest = get_hosting_client_credential(user.id, database_path=get_database_path())
        if (
            latest is None
            or latest["panel_origin"] != record["panel_origin"]
            or latest["encrypted_token"] != record["encrypted_token"]
        ):
            raise HTTPException(status_code=409, detail="The Game Panel connection changed. Please retry.")
        snapshot = await get_server_resources(origin, token, identifier)
        latest = get_hosting_client_credential(user.id, database_path=get_database_path())
        if (
            latest is None
            or latest["panel_origin"] != record["panel_origin"]
            or latest["encrypted_token"] != record["encrypted_token"]
        ):
            raise HTTPException(status_code=409, detail="The Game Panel connection changed. Please retry.")
        return {"server": {"identifier": identifier, **snapshot}}
    except HTTPException:
        raise
    except PterodactylRateLimitError as exc:
        retry_seconds = max(1, min(3600, int(exc.retry_after_seconds or 60)))
        update_hosting_monitoring_provider_state(
            retry_after_until=datetime.now(UTC) + timedelta(seconds=retry_seconds),
            failed=True,
            database_path=get_database_path(),
        )
        raise HTTPException(
            status_code=503,
            detail="The Panel is rate-limiting requests. Please retry after the indicated delay.",
            headers={"Retry-After": str(retry_seconds)},
        ) from None
    except (PterodactylError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    finally:
        if capacity_token is not None:
            release_hosting_monitoring_capacity_lease(
                capacity_token, database_path=get_database_path()
            )


@router.delete("/connect")
async def disconnect_pterodactyl(request: Request) -> dict[str, bool]:
    _require_csrf(request)
    user = get_session_user(request)
    return {"disconnected": delete_hosting_client_credential(user.id, database_path=get_database_path())}

@router.post("/servers/{identifier}/minecraft-java-approval")
async def request_minecraft_java_endpoint_approval(
    identifier: str,
    payload: EndpointApprovalRequest,
    request: Request,
) -> dict[str, object]:
    """Request admin approval for one customer-owned allocation; never ping it."""
    _require_csrf(request)
    user = get_session_user(request)
    if not hosting_support_enabled():
        raise HTTPException(status_code=503, detail="Hosting Support is not enabled by the operator.")
    if not bool(get_runtime_setting("modules.game_server_status")):
        raise HTTPException(status_code=503, detail="Minecraft Java status checks are not enabled by the operator.")
    try:
        database_path = get_database_path()
        resolver = build_pterodactyl_minecraft_endpoint_resolver(
            database_path=database_path
        )
        approval = await resolver.request_endpoint_approval(
            ServerReference(
                customer_id=user.id,
                server_id=identifier,
                game="minecraft_java",
            ),
            hostname=payload.allocation_ip,
            port=payload.allocation_port,
            database_path=database_path,
            expires_in_seconds=3600,
        )
    except PermissionError:
        # Do not reveal whether a guessed server identifier belongs to another account.
        raise HTTPException(status_code=404, detail="That server allocation is not available to this account.") from None
    except PterodactylError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {
        "approval_id": approval.approval_id,
        "status": approval.status.value,
        "expires_at": approval.expires_at,
        "message": "Request submitted for administrator review. No game-server connection was made.",
    }



@router.post("/servers/{identifier}/minecraft-bedrock-approval")
async def request_minecraft_bedrock_endpoint_approval(
    identifier: str,
    payload: EndpointApprovalRequest,
    request: Request,
) -> dict[str, object]:
    """Request admin approval for one customer-owned Bedrock allocation; never ping it."""
    _require_csrf(request)
    user = get_session_user(request)
    if not hosting_support_enabled():
        raise HTTPException(status_code=503, detail="Hosting Support is not enabled by the operator.")
    if not bool(get_runtime_setting("modules.game_server_status")):
        raise HTTPException(status_code=503, detail="Minecraft status checks are not enabled by the operator.")
    try:
        database_path = get_database_path()
        resolver = build_pterodactyl_minecraft_endpoint_resolver(
            database_path=database_path
        )
        approval = await resolver.request_endpoint_approval(
            ServerReference(
                customer_id=user.id,
                server_id=identifier,
                game="minecraft_bedrock",
            ),
            hostname=payload.allocation_ip,
            port=payload.allocation_port,
            database_path=database_path,
            expires_in_seconds=3600,
        )
    except PermissionError:
        # Do not reveal whether a guessed server identifier belongs to another account.
        raise HTTPException(status_code=404, detail="That server allocation is not available to this account.") from None
    except PterodactylError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {
        "approval_id": approval.approval_id,
        "status": approval.status.value,
        "expires_at": approval.expires_at,
        "message": "Request submitted for administrator review. No game-server connection was made.",
    }


@router.post("/servers/{identifier}/rust-a2s-approval")
async def request_rust_a2s_endpoint_approval(
    identifier: str,
    payload: EndpointApprovalRequest,
    request: Request,
) -> dict[str, object]:
    """Request admin approval for one customer-owned Rust A2S UDP allocation; never ping it."""
    _require_csrf(request)
    user = get_session_user(request)
    if not hosting_support_enabled():
        raise HTTPException(status_code=503, detail="Hosting Support is not enabled by the operator.")
    if not bool(get_runtime_setting("modules.game_server_status")):
        raise HTTPException(status_code=503, detail="Game-server status checks are not enabled by the operator.")
    try:
        database_path = get_database_path()
        resolver = build_pterodactyl_game_server_endpoint_resolver(
            database_path=database_path
        )
        approval = await resolver.request_endpoint_approval(
            ServerReference(
                customer_id=user.id,
                server_id=identifier,
                game="rust",
            ),
            hostname=payload.allocation_ip,
            port=payload.allocation_port,
            database_path=database_path,
            expires_in_seconds=3600,
        )
    except PermissionError:
        # Do not reveal whether a guessed server identifier belongs to another account.
        raise HTTPException(status_code=404, detail="That server allocation is not available to this account.") from None
    except PterodactylError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {
        "approval_id": approval.approval_id,
        "status": approval.status.value,
        "expires_at": approval.expires_at,
        "message": "Request submitted for administrator review. No game-server connection was made.",
    }



class CustomerServerSetupRequest(BaseModel):
    """Customer request for a new game server setup; all fields are untrusted text."""
    game: str = Field(min_length=1, max_length=120)
    edition: str = Field(default="", max_length=80)
    version: str = Field(default="", max_length=80)
    runtime: str = Field(default="", max_length=80)
    mod_loader: str = Field(default="", max_length=100)
    details: str = Field(default="", max_length=2000)


class CustomerServerSetupMessage(BaseModel):
    """One clarification attached to the signed-in customer's own request."""
    body: str = Field(min_length=1, max_length=2000)


@router.get("/server-setup-requests")
async def list_customer_server_setup_requests(request: Request) -> dict[str, object]:
    """List only the signed-in customer's game server setup requests."""
    user = get_session_user(request)
    from orinoco.hosting.server_setup_requests import list_customer_requests
    return {"requests": list_customer_requests(user.id, database_path=get_database_path())}


@router.post("/server-setup-requests", status_code=201)
async def create_customer_server_setup_request(
    payload: CustomerServerSetupRequest,
    request: Request,
) -> dict[str, object]:
    """Create or deduplicate a request without changing the Game Panel."""
    _require_csrf(request)
    user = get_session_user(request)
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        create_customer_request,
    )
    try:
        return create_customer_request(
            user.id,
            game=payload.game,
            edition=payload.edition,
            version=payload.version,
            runtime=payload.runtime,
            mod_loader=payload.mod_loader,
            details=payload.details,
            database_path=get_database_path(),
        )
    except ServerSetupRequestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/server-setup-requests/{request_id}/messages", status_code=201)
async def add_customer_server_setup_message(
    request_id: str,
    payload: CustomerServerSetupMessage,
    request: Request,
) -> dict[str, object]:
    """Add a clarification only to a request owned by the signed-in customer."""
    _require_csrf(request)
    user = get_session_user(request)
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        add_customer_clarification,
    )
    try:
        return {"request": add_customer_clarification(
            user.id, request_id, payload.body, database_path=get_database_path()
        )}
    except ServerSetupRequestError as exc:
        raise HTTPException(status_code=404 if "not be found" in str(exc) else 409, detail=str(exc)) from None
