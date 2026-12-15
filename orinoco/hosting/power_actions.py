"""Customer-scoped, confirmation-gated Pterodactyl power operations.

This module is the only application path that may request start/stop/restart.
It deliberately accepts a Discord message and an authenticated Orinoco owner ID,
never a model-generated provider URL, token, resource ID or HTTP payload.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any

from orinoco.actions.audit import record_action_event
from orinoco.approvals.policy import (
    AuthorizationContext,
    OperationClass,
    OperationIntent,
    ProviderCapabilities,
    evaluate_policy,
)
from orinoco.approvals.store import (
    ApprovalError,
    ApprovalStatus,
    consume_approval_request,
    create_approval_request,
    decide_approval_request,
    get_approval_request,
    revoke_approval_request,
)
from orinoco.db import get_database_path, get_hosting_client_credential
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    PterodactylError,
    PterodactylRateLimitError,
    configured_panel_origin,
    get_server_resources,
    list_accessible_servers,
    send_server_power_signal,
)
from orinoco.runtime_settings import get_runtime_setting

logger = logging.getLogger(__name__)

_POLICY_VERSION = "pterodactyl-power-v1"
_POWER_REQUEST = re.compile(
    r"^\s*(?:(?:can|could|would)\s+you\s+|i\s+(?:need|want)\s+you\s+to\s+|wnei\s+di\s+|alli\s+di\s+)?(?:please\s+)?"
    r"(?P<verb>start|stop|restart|reboot|cychwyn|dechrau|ddechrau|stopio|diffodd|ddiffodd|ailgychwyn)\b"
    r"\s+.{1,120}\s*[.!?]*$",
    re.IGNORECASE,
)
_SIGNAL_BY_VERB = {
    "start": "start",
    "cychwyn": "start",
    "dechrau": "start",
    "ddechrau": "start",
    "stop": "stop",
    "stopio": "stop",
    "diffodd": "stop",
    "ddiffodd": "stop",
    "restart": "restart",
    "reboot": "restart",
    "ailgychwyn": "restart",
}
_REQUIRED_PERMISSION = {
    "start": "control.start",
    "stop": "control.stop",
    "restart": "control.restart",
}
_EXPECTED_STATE = {"start": "running", "stop": "offline", "restart": "running"}


class PowerActionError(ValueError):
    """A safe, customer-displayable action workflow error."""


_POWER_ACTION_CANDIDATE = re.compile(
    r"^\s*(?:(?:can|could|would)\s+you\s+|i\s+(?:need|want)\s+you\s+to\s+|wnei\s+di\s+|alli\s+di\s+)?(?:please\s+)?"
    r"(?:start|stop|restart|reboot|cychwyn|dechrau|ddechrau|stopio|diffodd|ddiffodd|ailgychwyn)\b"
    r"(?:\s+.{1,120})?\s*[.!?]*$",
    re.IGNORECASE,
)


def is_power_action_candidate(message: str) -> bool:
    """Detect direct but not yet unambiguous power requests for safe clarification."""
    return (
        isinstance(message, str)
        and len(message) <= 1800
        and _POWER_ACTION_CANDIDATE.search(message.strip()) is not None
    )


def parse_power_action_request(message: str) -> str | None:
    """Return a canonical signal only for an explicit, bounded natural-language request."""
    if not isinstance(message, str) or len(message) > 1800:
        return None
    match = _POWER_REQUEST.fullmatch(message.strip())
    if match is None:
        return None
    return _SIGNAL_BY_VERB.get(match.group("verb").casefold())


def _record(
    *,
    operation: str,
    status: str,
    user_id: int,
    discord_user_id: str,
    action_ref: str | None = None,
    approval_id: str | None = None,
    server_identifier: str | None = None,
    confirmation_state: str = "not_required",
    summary: str | None = None,
    error_code: str | None = None,
    verification_status: str = "not_checked",
    database_path: Path,
) -> dict[str, Any]:
    return record_action_event(
        operation=operation,
        source="discord_dm",
        status=status,
        actor_user_id=user_id,
        discord_user_id=discord_user_id,
        server_identifier=server_identifier,
        action_ref=action_ref,
        approval_id=approval_id,
        confirmation_state=confirmation_state,
        result_summary=summary,
        error_code=error_code,
        verification_status=verification_status,
        database_path=database_path,
    )


def _intent_from_request(request: Any) -> OperationIntent:
    raw = request.intent
    try:
        return OperationIntent(
            requester_id=str(raw["requester_id"]),
            tenant_id=str(raw["tenant_id"]),
            provider_id=str(raw["provider_id"]),
            resource_id=str(raw["resource_id"]),
            operation=str(raw["operation"]),
            operation_class=OperationClass(str(raw["operation_class"])),
            required_capability=str(raw["required_capability"]),
            payload=raw["payload"],
            policy_version=str(raw["policy_version"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PowerActionError("The saved action request is invalid.") from exc


def _select_action_server(
    message: str,
    servers: list[dict[str, object]],
) -> dict[str, object] | None:
    """Resolve an exact Panel server name/identifier; never guess among multiple servers."""
    normalised = message.strip().casefold()
    matches: list[dict[str, object]] = []
    for server in servers:
        for field in ("name", "identifier"):
            value = server.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            candidate = value.strip().casefold()
            if re.search(rf"(?<![\w]){re.escape(candidate)}(?![\w])", normalised):
                matches.append(server)
                break
    # A server name may be repeated in both its display name and identifier;
    # deduplicate by the provider identifier before deciding whether it is unique.
    unique = {
        str(server.get("identifier")): server
        for server in matches
        if isinstance(server.get("identifier"), str)
    }
    if len(unique) == 1:
        return next(iter(unique.values()))
    if len(unique) > 1:
        return None

    # Preserve the explicit "called/named X" form, but never fall back to a
    # different sole server when the customer supplied an unknown target.
    hint_match = re.search(
        r"\b(?:called|named|o'r enw)\s+([\w .'-]{1,80}?)(?:\s+please)?\s*[.!?]*$",
        normalised,
        re.IGNORECASE,
    )
    if hint_match is not None:
        return None

    # Remove the action verb and generic possessive/server words. Any remaining
    # text is an explicit target hint and must match an accessible Panel server.
    target = re.sub(
        r"^\s*(?:(?:can|could|would)\s+you\s+|i\s+(?:need|want)\s+you\s+to\s+|wnei\s+di\s+|alli\s+di\s+)?(?:please\s+)?"
        r"(?:start|stop|restart|reboot|cychwyn|dechrau|ddechrau|stopio|diffodd|ddiffodd|ailgychwyn)\b",
        "",
        normalised,
        flags=re.IGNORECASE,
    )
    target = re.sub(r"\b(?:my|our|the|fy|ein|minecraft|rust|game|server|gweinydd|ngweinydd|please)\b", " ", target)
    target = re.sub(r"[.!?,'’]", " ", target)
    if target.strip():
        return None
    return servers[0] if len(servers) == 1 else None


def _fresh_credential(user_id: int, database_path: Path) -> dict[str, str]:
    record = get_hosting_client_credential(user_id, database_path=database_path)
    if record is None:
        raise PowerActionError("Your Pterodactyl connection is no longer available. Reconnect it in Orinoco.")
    origin = configured_panel_origin()
    if origin != record["panel_origin"]:
        raise PowerActionError("The configured Panel URL has changed. Reconnect your Pterodactyl account.")
    return record


def _credential_unchanged(
    user_id: int, record: dict[str, str], database_path: Path
) -> bool:
    latest = get_hosting_client_credential(user_id, database_path=database_path)
    return bool(
        latest is not None
        and latest["panel_origin"] == record["panel_origin"]
        and latest["encrypted_token"] == record["encrypted_token"]
    )


def _intent(
    *,
    user_id: int,
    server_identifier: str,
    signal: str,
    action_ref: str,
) -> OperationIntent:
    return OperationIntent(
        requester_id=str(user_id),
        tenant_id=f"pterodactyl-customer-{user_id}",
        provider_id="pterodactyl",
        resource_id=server_identifier,
        operation=f"pterodactyl.server.{signal}",
        operation_class=OperationClass.REVERSIBLE,
        required_capability=_REQUIRED_PERMISSION[signal],
        payload={"signal": signal, "action_ref": action_ref},
        policy_version=_POLICY_VERSION,
    )


def _policy_context(
    *,
    user_id: int,
    server_identifier: str,
    signal: str,
    permission_available: bool,
    policy_allowed: bool,
    intent: OperationIntent,
    matching_approval_digest: str | None,
) -> AuthorizationContext:
    tenant = f"pterodactyl-customer-{user_id}"
    return AuthorizationContext(
        requester_id=str(user_id),
        tenant_id=tenant,
        resource_tenant_id=tenant,
        provider_id="pterodactyl",
        resource_id=server_identifier,
        operation=f"pterodactyl.server.{signal}",
        operation_class=OperationClass.REVERSIBLE,
        required_capability=_REQUIRED_PERMISSION[signal],
        authenticated=True,
        provider_healthy=True,
        provider_permission=permission_available,
        administrator_policy_allowed=policy_allowed,
        # The customer explicitly requested this exact operation and must
        # separately confirm its immutable approval request.
        customer_consent_active=True,
        consent_required=False,
        matching_approval_digest=matching_approval_digest,
    )


async def create_power_action_request(
    *,
    user_id: int,
    discord_user_id: str,
    message: str,
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Create an expiring exact-operation approval; never call the power endpoint."""
    database_path = database_path or get_database_path()
    signal = parse_power_action_request(message)
    if signal is None:
        raise PowerActionError("I couldn't identify a supported start, stop or restart request.")
    operation = f"pterodactyl.server.{signal}"

    def unavailable(summary: str, *, server_identifier: str | None = None) -> dict[str, Any]:
        event = _record(
            operation=operation,
            status="unavailable",
            user_id=user_id,
            discord_user_id=discord_user_id,
            server_identifier=server_identifier,
            summary=summary,
            database_path=database_path,
        )
        return {
            "status": "unavailable",
            "action_ref": event["action_ref"],
            "message": summary,
        }

    def already_in_state(summary: str, *, server_identifier: str) -> dict[str, Any]:
        event = _record(
            operation=operation,
            status="succeeded",
            user_id=user_id,
            discord_user_id=discord_user_id,
            server_identifier=server_identifier,
            summary=summary,
            verification_status="verified",
            database_path=database_path,
        )
        return {
            "status": "succeeded",
            "action_ref": event["action_ref"],
            "message": summary,
        }

    if (
        not bool(get_runtime_setting("modules.discord"))
        or not bool(get_runtime_setting("discord.dm_support_enabled"))
    ):
        return unavailable("Discord private support is currently disabled.")
    if not bool(get_runtime_setting("modules.hosting_support")):
        return unavailable("Cymru Hosting server support is currently disabled.")
    if not bool(get_runtime_setting("hosting.customer_power_actions_enabled")):
        return unavailable("Customer server start, stop and restart actions are disabled by the administrator.")
    try:
        record = _fresh_credential(user_id, database_path)
        token = decrypt_client_token(record["encrypted_token"])
        servers = await list_accessible_servers(record["panel_origin"], token)
    except (PterodactylError, RuntimeError, ValueError):
        return unavailable("I couldn't verify your current Pterodactyl connection. Please check it in Orinoco and try again.")

    if not _credential_unchanged(user_id, record, database_path):
        return unavailable("Your Pterodactyl connection changed during the request. Please try again.")

    selected = _select_action_server(message, servers)
    if selected is None:
        return unavailable("I couldn't identify exactly one of your servers. Please repeat the request with its full server name.")
    server_identifier = str(selected["identifier"])
    server_name = str(selected["name"])
    permissions = selected.get("permissions")
    required_permission = _REQUIRED_PERMISSION[signal]
    permission_available = isinstance(permissions, list) and required_permission in permissions
    if not permission_available:
        diagnostic = selected.get("permission_diagnostics")
        if not isinstance(diagnostic, dict):
            diagnostic = {}
        granted_permissions = (
            sorted(
                item for item in permissions
                if isinstance(item, str) and item in {
                    "control.start", "control.stop", "control.restart"
                }
            )
            if isinstance(permissions, list)
            else []
        )
        logger.warning(
            "Pterodactyl power action denied by server permission check",
            extra={
                "event_code": "hosting.power_permission_denied",
                "server_identifier": server_identifier,
                "required_permission": required_permission,
                "is_server_owner": selected.get("is_server_owner") is True,
                "granted_permissions": granted_permissions,
                "permission_meta_present": diagnostic.get("meta_present") is True,
                "owner_flag_present": diagnostic.get("owner_flag_present") is True,
                "owner_flag_value": diagnostic.get("owner_flag_value") is True,
                "user_permissions_present": diagnostic.get("user_permissions_present") is True,
                "user_permissions_is_list": diagnostic.get("user_permissions_is_list") is True,
                "user_permissions_count": diagnostic.get("user_permissions_count", 0),
            },
        )
        return unavailable(
            "Your Pterodactyl account does not have permission to perform that action on this server.",
            server_identifier=server_identifier,
        )

    try:
        snapshot = await get_server_resources(record["panel_origin"], token, server_identifier)
    except PterodactylError:
        return unavailable(
            "I couldn't verify the server's current state, so I haven't requested a change.",
            server_identifier=server_identifier,
        )
    if not _credential_unchanged(user_id, record, database_path):
        return unavailable(
            "Your Pterodactyl connection changed during the request. Please try again.",
            server_identifier=server_identifier,
        )
    state = snapshot.get("current_state")
    if state not in {"running", "offline"}:
        return unavailable(
            "The server is already changing state. Please wait for it to settle before requesting another action.",
            server_identifier=server_identifier,
        )
    if signal == "start" and state == "running":
        return already_in_state(
            "That server is already running; no change was needed.",
            server_identifier=server_identifier,
        )
    if signal == "stop" and state == "offline":
        return already_in_state(
            "That server is already stopped; no change was needed.",
            server_identifier=server_identifier,
        )
    if signal == "restart" and state != "running":
        return unavailable("I can only restart a server that is currently running.", server_identifier=server_identifier)

    event = _record(
        operation=operation,
        status="requested",
        user_id=user_id,
        discord_user_id=discord_user_id,
        server_identifier=server_identifier,
        summary=f"Customer requested {signal} for {server_name}.",
        database_path=database_path,
    )
    action_ref = str(event["action_ref"])
    intent = _intent(
        user_id=user_id,
        server_identifier=server_identifier,
        signal=signal,
        action_ref=action_ref,
    )
    capabilities = ProviderCapabilities(
        "pterodactyl", server_identifier,
        frozenset(item for item in permissions if isinstance(item, str)),
    )
    decision = evaluate_policy(
        _policy_context(
            user_id=user_id,
            server_identifier=server_identifier,
            signal=signal,
            permission_available=permission_available,
            policy_allowed=True,
            intent=intent,
            matching_approval_digest=None,
        ),
        capabilities,
        intent,
    )
    if decision.allowed or not decision.approval_required:
        _record(
            operation=operation,
            status="rejected",
            user_id=user_id,
            discord_user_id=discord_user_id,
            action_ref=action_ref,
            server_identifier=server_identifier,
            summary="The operation did not meet the required approval policy.",
            error_code=decision.reason,
            database_path=database_path,
        )
        raise PowerActionError("That server action did not pass Orinoco's safety checks.")

    try:
        approval = create_approval_request(
            user_id,
            intent,
            expires_in_seconds=300,
            database_path=database_path,
        )
    except (ApprovalError, ValueError):
        _record(
            operation=operation,
            status="failed",
            user_id=user_id,
            discord_user_id=discord_user_id,
            action_ref=action_ref,
            server_identifier=server_identifier,
            summary="Orinoco could not save the confirmation request. No server action was sent.",
            error_code="approval_storage_failed",
            database_path=database_path,
        )
        raise PowerActionError("I couldn't safely save the confirmation request. No server change was made.") from None

    _record(
        operation=operation,
        status="awaiting_confirmation",
        user_id=user_id,
        discord_user_id=discord_user_id,
        action_ref=action_ref,
        approval_id=approval.approval_id,
        server_identifier=server_identifier,
        confirmation_state="pending",
        summary=f"Waiting for customer confirmation to {signal} {server_name}.",
        database_path=database_path,
    )
    return {
        "status": "awaiting_confirmation",
        "action_ref": action_ref,
        "approval_id": approval.approval_id,
        "server_name": server_name,
        "signal": signal,
        "expires_at": approval.expires_at,
    }


async def approve_and_execute_power_action(
    *,
    approval_id: str,
    user_id: int,
    discord_user_id: str,
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Approve and execute one exact action after fresh ownership and permission checks."""
    database_path = database_path or get_database_path()
    if not isinstance(approval_id, str) or not re.fullmatch(r"[a-f0-9]{32}", approval_id):
        raise PowerActionError("That action confirmation reference is invalid.")
    request = get_approval_request(approval_id, user_id, database_path=database_path)
    if request is None:
        raise PowerActionError("I couldn't find that action request for your linked account.")
    if request.status in {
        ApprovalStatus.EXPIRED,
        ApprovalStatus.INVALIDATED,
        ApprovalStatus.REVOKED,
    }:
        try:
            terminal_intent = _intent_from_request(request)
            terminal_payload = terminal_intent.canonical_payload()
            terminal_ref = terminal_payload.get("action_ref")
            if isinstance(terminal_ref, str) and re.fullmatch(
                r"ORI-ACT-[0-9]{8}-[A-F0-9]{16}", terminal_ref
            ):
                _record(
                    operation=terminal_intent.operation,
                    status="cancelled",
                    user_id=user_id,
                    discord_user_id=discord_user_id,
                    action_ref=terminal_ref,
                    approval_id=approval_id,
                    server_identifier=terminal_intent.resource_id,
                    confirmation_state="pending",
                    summary="This action confirmation expired or was invalidated. No server change was made.",
                    error_code=f"approval_{request.status.value}",
                    database_path=database_path,
                )
        except PowerActionError:
            pass
        raise PowerActionError("That action confirmation has expired or was invalidated. No server change was made.")
    if request.status is ApprovalStatus.PENDING:
        try:
            request = decide_approval_request(
                approval_id,
                user_id,
                approve=True,
                actor_user_id=user_id,
                database_path=database_path,
            )
        except ApprovalError as exc:
            raise PowerActionError(str(exc)) from None
    if request.status is not ApprovalStatus.APPROVED:
        raise PowerActionError("That action request is no longer awaiting confirmation.")

    intent = _intent_from_request(request)
    payload = intent.canonical_payload()
    action_ref = payload.get("action_ref")
    signal = payload.get("signal")
    if (
        not isinstance(action_ref, str)
        or not re.fullmatch(r"ORI-ACT-[0-9]{8}-[A-F0-9]{16}", action_ref)
        or signal not in {"start", "stop", "restart"}
        or intent.operation != f"pterodactyl.server.{signal}"
        or intent.requester_id != str(user_id)
        or request.intent_digest != intent.canonical_digest()
    ):
        raise PowerActionError("The saved action confirmation does not match its original request.")
    server_identifier = intent.resource_id
    operation = intent.operation
    server_name = "your server"

    def fail(summary: str, code: str) -> dict[str, Any]:
        _record(
            operation=operation,
            status="failed",
            user_id=user_id,
            discord_user_id=discord_user_id,
            action_ref=action_ref,
            approval_id=approval_id,
            server_identifier=server_identifier,
            confirmation_state="confirmed",
            summary=summary,
            error_code=code,
            verification_status="unverified",
            database_path=database_path,
        )
        try:
            revoke_approval_request(approval_id, user_id, database_path=database_path)
        except ApprovalError:
            pass
        return {"status": "failed", "action_ref": action_ref, "message": summary}

    if (
        not bool(get_runtime_setting("modules.discord"))
        or not bool(get_runtime_setting("discord.dm_support_enabled"))
        or not bool(get_runtime_setting("modules.hosting_support"))
        or not bool(get_runtime_setting("hosting.customer_power_actions_enabled"))
    ):
        return fail("Server power actions were disabled before confirmation. No change was made.", "policy_disabled")

    try:
        record = _fresh_credential(user_id, database_path)
        token = decrypt_client_token(record["encrypted_token"])
        servers = await list_accessible_servers(record["panel_origin"], token)
    except (PterodactylError, RuntimeError, ValueError):
        return fail("I couldn't re-verify your Pterodactyl connection. No change was made.", "provider_unavailable")

    matches = [item for item in servers if item.get("identifier") == server_identifier]
    if len(matches) != 1:
        return fail("That server is no longer available to your linked Pterodactyl account. No change was made.", "ownership_changed")
    server = matches[0]
    server_name = str(server.get("name") or "your server")
    permissions = server.get("permissions")
    permission_available = (
        isinstance(permissions, list)
        and _REQUIRED_PERMISSION[str(signal)] in permissions
    )
    if not permission_available:
        return fail("Your Pterodactyl permission for this action is no longer available. No change was made.", "provider_permission_lost")

    capabilities = ProviderCapabilities(
        "pterodactyl", server_identifier,
        frozenset(item for item in permissions if isinstance(item, str)),
    )
    decision = evaluate_policy(
        _policy_context(
            user_id=user_id,
            server_identifier=server_identifier,
            signal=str(signal),
            permission_available=True,
            policy_allowed=True,
            intent=intent,
            matching_approval_digest=request.intent_digest,
        ),
        capabilities,
        intent,
    )
    if not decision.allowed:
        return fail("The action no longer passes Orinoco's safety policy. No change was made.", decision.reason)

    try:
        snapshot = await get_server_resources(record["panel_origin"], token, server_identifier)
    except PterodactylError:
        return fail("I couldn't verify the server's current state. No change was made.", "state_unavailable")
    if not _credential_unchanged(user_id, record, database_path):
        return fail("Your Pterodactyl connection changed during confirmation. No change was made.", "credential_changed")

    state = snapshot.get("current_state")
    if state not in {"running", "offline"}:
        return fail("The server is already changing state. No action was sent.", "state_transitioning")
    if signal == "start" and state == "running":
        target_state = "running"
        already_target = True
    elif signal == "stop" and state == "offline":
        target_state = "offline"
        already_target = True
    elif signal == "restart" and state != "running":
        return fail("The server is no longer running, so restart was not sent.", "state_changed")
    else:
        target_state = _EXPECTED_STATE[str(signal)]
        already_target = False

    _record(
        operation=operation,
        status="executing",
        user_id=user_id,
        discord_user_id=discord_user_id,
        action_ref=action_ref,
        approval_id=approval_id,
        server_identifier=server_identifier,
        confirmation_state="confirmed",
        summary=f"Executing confirmed {signal} request for {server_name}.",
        database_path=database_path,
    )
    if not consume_approval_request(
        approval_id,
        user_id,
        request.intent_digest,
        database_path=database_path,
    ):
        return fail("This confirmation has already been used or has expired. No change was sent.", "approval_consumed")

    # Close the credential-replacement window as tightly as possible after the
    # single-use approval is consumed and immediately before the provider call.
    if not _credential_unchanged(user_id, record, database_path):
        return fail("Your Pterodactyl connection changed before execution. No change was sent.", "credential_changed")

    if not already_target:
        try:
            await send_server_power_signal(
                record["panel_origin"], token, server_identifier, str(signal)
            )
        except PterodactylRateLimitError:
            return fail("The Panel is rate-limiting actions. No further attempt was made; please try again later.", "provider_rate_limited")
        except PterodactylError:
            return fail("The Panel rejected or could not complete the action. Please check the server in your Panel.", "provider_action_failed")

    verified = already_target
    if not already_target:
        initial_resources = snapshot.get("resources")
        initial_uptime = (
            initial_resources.get("uptime")
            if isinstance(initial_resources, dict)
            else None
        )
        transition_seen = False
        observed_states: set[str] = set()
        poll_errors = 0
        latest_uptime: int | float | None = None
        # Allow slower game/container restarts time to settle. A timeout must
        # never cause the power signal to be resent.
        for attempt in range(45):
            await asyncio.sleep(2.0)
            try:
                latest = await get_server_resources(record["panel_origin"], token, server_identifier)
            except PterodactylError:
                poll_errors += 1
                continue
            latest_state = latest.get("current_state")
            if isinstance(latest_state, str):
                observed_states.add(latest_state)
            if latest_state in {"starting", "stopping", "offline"}:
                transition_seen = True
            if signal == "restart":
                latest_resources = latest.get("resources")
                latest_uptime = (
                    latest_resources.get("uptime")
                    if isinstance(latest_resources, dict)
                    else None
                )
                uptime_reset = (
                    isinstance(initial_uptime, (int, float))
                    and not isinstance(initial_uptime, bool)
                    and isinstance(latest_uptime, (int, float))
                    and not isinstance(latest_uptime, bool)
                    and latest_uptime < initial_uptime
                )
                if latest_state == "running" and (transition_seen or uptime_reset):
                    verified = True
                    break
            elif latest_state == target_state:
                verified = True
                break
        if not verified:
            logger.warning(
                "Pterodactyl power action state verification timed out",
                extra={
                    "event_code": "hosting.power_verification_timeout",
                    "action_ref": action_ref,
                    "server_identifier": server_identifier,
                    "operation": operation,
                    "observed_states": sorted(observed_states),
                    "poll_errors": poll_errors,
                    "initial_uptime": initial_uptime,
                    "latest_uptime": latest_uptime,
                },
            )
    if verified:
        summary = (
            f"{server_name} was already in the requested state."
            if already_target
            else (
                f"Panel accepted the {signal} request and fresh status checks verified "
                + ("a restart transition" if signal == "restart" else target_state)
                + "."
            )
        )
        _record(
            operation=operation,
            status="succeeded",
            user_id=user_id,
            discord_user_id=discord_user_id,
            action_ref=action_ref,
            approval_id=approval_id,
            server_identifier=server_identifier,
            confirmation_state="confirmed",
            summary=summary,
            verification_status="verified",
            database_path=database_path,
        )
        return {"status": "succeeded", "action_ref": action_ref, "message": summary}

    summary = (
        f"The Panel accepted the {signal} request for {server_name}, but Orinoco could not verify the expected state. Please check the Panel before retrying."
    )
    _record(
        operation=operation,
        status="failed",
        user_id=user_id,
        discord_user_id=discord_user_id,
        action_ref=action_ref,
        approval_id=approval_id,
        server_identifier=server_identifier,
        confirmation_state="confirmed",
        summary=summary,
        error_code="verification_unconfirmed",
        verification_status="unverified",
        database_path=database_path,
    )
    return {"status": "failed", "action_ref": action_ref, "message": summary}


def reconcile_customer_power_action_history(
    user_id: int,
    *,
    database_path: Path | None = None,
) -> int:
    """Reflect expired/revoked approvals in the customer-visible action history."""
    database_path = database_path or get_database_path()
    from orinoco.actions.audit import list_action_events

    events = list_action_events(
        actor_user_id=user_id,
        limit=500,
        database_path=database_path,
    )
    latest_by_action: dict[str, dict[str, Any]] = {}
    for event in events:
        action_ref = event.get("action_ref")
        if isinstance(action_ref, str) and action_ref not in latest_by_action:
            latest_by_action[action_ref] = event

    reconciled = 0
    for event in latest_by_action.values():
        if event.get("status") != "awaiting_confirmation":
            continue
        approval_id = event.get("approval_id")
        discord_user_id = event.get("discord_user_id")
        if (
            not isinstance(approval_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", approval_id)
            or not isinstance(discord_user_id, str)
            or not re.fullmatch(r"[0-9]{1,24}", discord_user_id)
        ):
            continue
        try:
            approval = get_approval_request(
                approval_id,
                user_id,
                database_path=database_path,
            )
        except ApprovalError:
            continue
        if approval is None or approval.status not in {
            ApprovalStatus.EXPIRED,
            ApprovalStatus.INVALIDATED,
            ApprovalStatus.REVOKED,
            ApprovalStatus.REJECTED,
        }:
            continue

        rejected = approval.status is ApprovalStatus.REJECTED
        summary = (
            "The customer declined this action request. No server change was made."
            if rejected
            else (
                "The five-minute confirmation window expired. No server change was made."
                if approval.status is ApprovalStatus.EXPIRED
                else "This request was invalidated after an account, connection or administrator policy change. No server change was made."
            )
        )
        _record(
            operation=str(event["operation"]),
            status="rejected" if rejected else "cancelled",
            user_id=user_id,
            discord_user_id=discord_user_id,
            action_ref=str(event["action_ref"]),
            approval_id=approval_id,
            server_identifier=(
                str(event["server_identifier"])
                if event.get("server_identifier") is not None else None
            ),
            confirmation_state="declined" if rejected else "pending",
            summary=summary,
            error_code=f"approval_{approval.status.value}",
            database_path=database_path,
        )
        reconciled += 1
    return reconciled


def reject_power_action_request(
    *,
    approval_id: str,
    user_id: int,
    discord_user_id: str,
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Reject one pending customer-owned action request without calling the provider."""
    database_path = database_path or get_database_path()
    if not isinstance(approval_id, str) or not re.fullmatch(r"[a-f0-9]{32}", approval_id):
        raise PowerActionError("That action confirmation reference is invalid.")
    request = get_approval_request(approval_id, user_id, database_path=database_path)
    if request is None or request.status is not ApprovalStatus.PENDING:
        raise PowerActionError("That action request is not awaiting your confirmation.")
    intent = _intent_from_request(request)
    payload = intent.canonical_payload()
    action_ref = payload.get("action_ref")
    if not isinstance(action_ref, str) or not re.fullmatch(
        r"ORI-ACT-[0-9]{8}-[A-F0-9]{16}", action_ref
    ):
        raise PowerActionError("The saved action confirmation is invalid.")
    try:
        decide_approval_request(
            approval_id,
            user_id,
            approve=False,
            actor_user_id=user_id,
            database_path=database_path,
        )
    except ApprovalError as exc:
        raise PowerActionError(str(exc)) from None
    _record(
        operation=intent.operation,
        status="rejected",
        user_id=user_id,
        discord_user_id=discord_user_id,
        action_ref=action_ref,
        approval_id=approval_id,
        server_identifier=intent.resource_id,
        confirmation_state="declined",
        summary="Customer declined the server action request.",
        database_path=database_path,
    )
    return {"status": "rejected", "action_ref": action_ref, "message": "The action was cancelled. No server change was made."}
