"""Confirmed, customer-scoped Pterodactyl power actions for private Discord support.

The model never selects a provider operation or server ID. This module parses a
small allowlist, resolves resources from the customer's live Client API inventory,
binds a one-time owner approval to the exact intent, and rechecks authorization
immediately before the single provider request.
"""

from __future__ import annotations

import asyncio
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
    list_pending_approval_requests,
    revoke_approval_request,
)
from orinoco.db import (
    get_database_path,
    get_discord_linked_user_id,
    get_hosting_client_credential,
)
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    PterodactylError,
    PterodactylOutcomeUnknownError,
    configured_panel_origin,
    get_server_permissions,
    get_server_resources,
    list_accessible_servers,
    send_server_power_signal,
)
from orinoco.runtime_settings import get_runtime_setting

_POLICY_VERSION = "pterodactyl-power-v1"
_REQUEST_TTL_SECONDS = 300
_ACTIONS = {
    "start": ("pterodactyl.server.start", "control.start", "start"),
    "stop": ("pterodactyl.server.stop", "control.stop", "stop"),
    "restart": ("pterodactyl.server.restart", "control.restart", "restart"),
    "reboot": ("pterodactyl.server.restart", "control.restart", "restart"),
}
_ACTION_REQUEST = re.compile(
    r"^\s*(?:(?:can|could)\s+you\s+)?(?:please\s+)?"
    r"(?P<verb>start|stop|restart|reboot)\b(?P<target>.*)$",
    re.IGNORECASE,
)
_SERVER_WORD = re.compile(r"\b(?:server|servers|gweinydd|gweinyddion)\b", re.IGNORECASE)
_CONFIRM = re.compile(r"^\s*confirm\s+([a-f0-9]{32})\s*$", re.IGNORECASE)
_CANCEL = re.compile(r"^\s*cancel\s+([a-f0-9]{32})\s*$", re.IGNORECASE)


class CustomerPowerActionError(ValueError):
    """A safe, customer-displayable power action rejection."""


def _power_actions_enabled() -> bool:
    """Require both the hosting module and a deliberate administrator opt-in."""
    return bool(
        get_runtime_setting("modules.hosting_support")
        and get_runtime_setting("discord.dm_support_enabled")
        and get_runtime_setting("hosting.customer_power_actions")
        and str(get_runtime_setting("hosting.panel_url")).strip()
    )


def _parse_action(message: str) -> tuple[str, str] | None:
    if not isinstance(message, str) or len(message) > 1800:
        return None
    match = _ACTION_REQUEST.fullmatch(message)
    if match is None or not _SERVER_WORD.search(match.group("target")):
        return None
    verb = match.group("verb").lower()
    operation, _permission, signal = _ACTIONS[verb]
    return operation, signal


def _resolve_server(message: str, servers: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Select only a unique exact name/identifier from this customer's fresh list."""
    matches: list[dict[str, Any]] = []
    for server in servers:
        identifier = server.get("identifier")
        name = server.get("name")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
            continue
        name = name if isinstance(name, str) else "Unnamed server"
        id_match = bool(re.search(
            rf"(?<![A-Za-z0-9]){re.escape(identifier)}(?![A-Za-z0-9])",
            message,
            re.IGNORECASE,
        ))
        name_match = bool(name and re.search(
            rf"(?<!\w){re.escape(name)}(?!\w)",
            message,
            re.IGNORECASE,
        ))
        if id_match or name_match:
            matches.append({"identifier": identifier, "name": name[:100]})
    if len(matches) == 1:
        return matches[0]
    if not matches and len(servers) == 1:
        only = servers[0]
        identifier = only.get("identifier")
        if isinstance(identifier, str) and re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
            name = only.get("name")
            return {"identifier": identifier, "name": str(name or "Unnamed server")[:100]}
    return None


async def _record(
    *,
    operation: str,
    status: str,
    user_id: int | None,
    discord_user_id: str,
    action_ref: str | None = None,
    server_identifier: str | None = None,
    confirmation_state: str = "not_required",
    result_summary: str | None = None,
    error_code: str | None = None,
    verification_status: str = "not_checked",
    database_path: Path,
) -> dict[str, Any]:
    return await asyncio.to_thread(
        record_action_event,
        operation=operation,
        source="discord_dm",
        status=status,
        actor_user_id=user_id,
        discord_user_id=discord_user_id,
        action_ref=action_ref,
        server_identifier=server_identifier,
        confirmation_state=confirmation_state,
        result_summary=result_summary,
        error_code=error_code,
        verification_status=verification_status,
        database_path=database_path,
    )


async def _customer_connection(user_id: int, database_path: Path) -> tuple[str, str, dict[str, str]]:
    if not _power_actions_enabled():
        raise CustomerPowerActionError(
            "Customer server power actions are disabled by the Cymru Hosting administrator."
        )
    record = await asyncio.to_thread(
        get_hosting_client_credential, user_id, database_path=database_path
    )
    if record is None:
        raise CustomerPowerActionError(
            "Your Orinoco account has no connected Pterodactyl Client API key. Link your hosting account first."
        )
    try:
        origin = configured_panel_origin()
        if origin != record["panel_origin"]:
            raise CustomerPowerActionError(
                "The administrator-configured Panel address has changed. Reconnect your hosting account."
            )
        token = decrypt_client_token(record["encrypted_token"])
    except (RuntimeError, ValueError) as exc:
        raise CustomerPowerActionError(str(exc)) from None
    return origin, token, record


async def _linked_user(discord_user_id: str, database_path: Path) -> int | None:
    return await asyncio.to_thread(
        get_discord_linked_user_id, discord_user_id, database_path=database_path
    )


def _intent_from_request(request: Any) -> OperationIntent:
    data = request.intent
    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise CustomerPowerActionError("The saved confirmation request is invalid.")
    try:
        intent = OperationIntent(
            requester_id=str(data["requester_id"]),
            tenant_id=str(data["tenant_id"]),
            provider_id=str(data["provider_id"]),
            resource_id=str(data["resource_id"]),
            operation=str(data["operation"]),
            operation_class=OperationClass(str(data["operation_class"])),
            required_capability=str(data["required_capability"]),
            payload=payload,
            policy_version=str(data["policy_version"]),
        )
    except (KeyError, TypeError, ValueError):
        raise CustomerPowerActionError("The saved confirmation request is invalid.") from None
    if (
        intent.requester_id != str(request.owner_user_id)
        or intent.tenant_id != f"user:{request.owner_user_id}"
        or not re.fullmatch(r"[A-Za-z0-9]{1,64}", intent.resource_id)
        or intent.provider_id != "pterodactyl"
        or intent.operation not in {item[0] for item in _ACTIONS.values()}
        or intent.operation_class is not OperationClass.REVERSIBLE
        or intent.required_capability != "server_power"
        or intent.policy_version != _POLICY_VERSION
        or set(intent.payload) != {"signal", "action_ref"}
        or intent.payload.get("signal") not in {"start", "stop", "restart"}
        or not isinstance(intent.payload.get("action_ref"), str)
        or not re.fullmatch(r"ORI-ACT-[0-9]{8}-[A-F0-9]{8}", intent.payload["action_ref"])
    ):
        raise CustomerPowerActionError("The saved confirmation request is not an approved power operation.")
    return intent


async def _request_power_action(
    user_id: int,
    discord_user_id: str,
    message: str,
    *,
    database_path: Path,
) -> str:
    parsed = _parse_action(message)
    if parsed is None:
        return ""
    operation, signal = parsed
    action_details = next((item for item in _ACTIONS.values() if item[0] == operation and item[2] == signal), None)
    if action_details is None:
        return "I don't recognise that server power operation."
    action_ref_event = await _record(
        operation=operation,
        status="requested",
        user_id=user_id,
        discord_user_id=discord_user_id,
        result_summary="Customer requested a server power operation through Discord DM.",
        database_path=database_path,
    )
    action_ref = str(action_ref_event["action_ref"])
    try:
        origin, token, _credential_record = await _customer_connection(user_id, database_path)
        servers = await list_accessible_servers(origin, token)
        selected = _resolve_server(message, servers)
        if selected is None:
            names = [
                f"{str(item.get('name', 'Unnamed server'))[:100]} ({str(item.get('identifier', 'unknown'))[:64]})"
                for item in servers[:20]
            ]
            await _record(
                operation=operation, status="requested", user_id=user_id,
                discord_user_id=discord_user_id, action_ref=action_ref,
                result_summary="Waiting for the customer to identify one server.",
                database_path=database_path,
            )
            if names:
                return "I found more than one server, or couldn't identify the one you meant. Please repeat your request and include one exact server name or identifier, for example: restart Survival World server. Your servers: " + ", ".join(names)
            await _record(
                operation=operation, status="unavailable", user_id=user_id,
                discord_user_id=discord_user_id, action_ref=action_ref,
                result_summary="The linked Pterodactyl account exposed no servers.",
                error_code="no_accessible_servers",
                database_path=database_path,
            )
            return "Your linked Pterodactyl account does not currently expose any servers."
        _operation, permission, signal = action_details
        permissions = await get_server_permissions(origin, token, selected["identifier"])
        if permission not in permissions:
            await _record(
                operation=operation, status="unavailable", user_id=user_id,
                discord_user_id=discord_user_id, action_ref=action_ref,
                server_identifier=selected["identifier"],
                result_summary="The linked Pterodactyl credential does not have the required power permission.",
                error_code="provider_permission_denied",
                database_path=database_path,
            )
            return f"I can't {signal} {selected['name']} because your Pterodactyl key doesn't have the required permission. No change was made."
        intent = OperationIntent(
            requester_id=str(user_id),
            tenant_id=f"user:{user_id}",
            provider_id="pterodactyl",
            resource_id=selected["identifier"],
            operation=operation,
            operation_class=OperationClass.REVERSIBLE,
            required_capability="server_power",
            payload={"signal": signal, "action_ref": action_ref},
            policy_version=_POLICY_VERSION,
        )
        pending_requests = await asyncio.to_thread(
            list_pending_approval_requests,
            user_id,
            limit=50,
            database_path=database_path,
        )
        for pending_request in pending_requests:
            try:
                pending_intent = _intent_from_request(pending_request)
            except CustomerPowerActionError:
                continue
            if pending_intent.resource_id == intent.resource_id:
                await _record(
                    operation=operation, status="cancelled", user_id=user_id,
                    discord_user_id=discord_user_id, action_ref=action_ref,
                    server_identifier=selected["identifier"],
                    confirmation_state="declined",
                    result_summary="Duplicate request ignored because an action is already awaiting confirmation for this server.",
                    error_code="duplicate_pending_action",
                    database_path=database_path,
                )
                return (
                    f"There is already a pending {pending_intent.payload['signal']} request for this server. "
                    f"Please use confirm {pending_request.approval_id} or cancel {pending_request.approval_id} before requesting another change. "
                    f"Existing action reference: {pending_intent.payload['action_ref']}."
                )
        approval = await asyncio.to_thread(
            create_approval_request,
            user_id,
            intent,
            expires_in_seconds=_REQUEST_TTL_SECONDS,
            database_path=database_path,
        )
        await _record(
            operation=operation, status="awaiting_confirmation", user_id=user_id,
            discord_user_id=discord_user_id, action_ref=action_ref,
            server_identifier=selected["identifier"],
            confirmation_state="pending",
            result_summary="Waiting for the customer to confirm this exact server power operation.",
            database_path=database_path,
        )
        return (
            f"You're asking me to {signal} {selected['name']}. This may interrupt players. "
            f"To proceed, reply exactly: confirm {approval.approval_id} within five minutes. "
            f"To cancel, reply: cancel {approval.approval_id}. I'll recheck your account, server ownership and Pterodactyl permissions before doing anything. "
            f"Action reference: {action_ref}."
        )
    except (CustomerPowerActionError, PterodactylError, ApprovalError, RuntimeError, ValueError) as exc:
        await _record(
            operation=operation, status="unavailable", user_id=user_id,
            discord_user_id=discord_user_id, action_ref=action_ref,
            result_summary="The requested server power action could not be prepared.",
            error_code="power_action_unavailable",
            database_path=database_path,
        )
        return str(exc)


async def _cancel_power_action(
    user_id: int, discord_user_id: str, approval_id: str, *, database_path: Path
) -> str:
    request = await asyncio.to_thread(
        get_approval_request, approval_id, user_id, database_path=database_path
    )
    if request is None:
        return "I couldn't find that confirmation request for your linked account."
    try:
        intent = _intent_from_request(request)
    except CustomerPowerActionError:
        return "That confirmation reference is not a customer server power request."
    if request.status is not ApprovalStatus.PENDING:
        if request.status in {ApprovalStatus.EXPIRED, ApprovalStatus.INVALIDATED, ApprovalStatus.REVOKED}:
            await _record(
                operation=intent.operation, status="unavailable", user_id=user_id,
                discord_user_id=discord_user_id,
                action_ref=str(intent.payload["action_ref"]),
                server_identifier=intent.resource_id,
                confirmation_state="pending",
                result_summary=f"The pending confirmation is {request.status.value}; no provider action was attempted.",
                error_code=f"approval_{request.status.value}",
                database_path=database_path,
            )
        return f"That request is already {request.status.value} and can't be cancelled."
    revoked = await asyncio.to_thread(
        revoke_approval_request, approval_id, user_id, database_path=database_path
    )
    if not revoked:
        return "That request is no longer pending, so no change was made."
    await _record(
        operation=intent.operation, status="cancelled", user_id=user_id,
        discord_user_id=discord_user_id,
        action_ref=str(intent.payload["action_ref"]),
        server_identifier=intent.resource_id,
        confirmation_state="declined",
        result_summary="Customer cancelled the pending server power operation.",
        database_path=database_path,
    )
    return "Cancelled. No server change was made."


async def _confirm_power_action(
    user_id: int, discord_user_id: str, approval_id: str, *, database_path: Path
) -> str:
    request = await asyncio.to_thread(
        get_approval_request, approval_id, user_id, database_path=database_path
    )
    if request is None:
        return "I couldn't find that confirmation request for your linked account."
    try:
        intent = _intent_from_request(request)
    except CustomerPowerActionError:
        return "That confirmation reference is not a customer server power request."
    action_ref = str(intent.payload["action_ref"])
    if request.status is not ApprovalStatus.PENDING:
        if request.status in {ApprovalStatus.EXPIRED, ApprovalStatus.INVALIDATED, ApprovalStatus.REVOKED}:
            await _record(
                operation=intent.operation, status="unavailable", user_id=user_id,
                discord_user_id=discord_user_id, action_ref=action_ref,
                server_identifier=intent.resource_id, confirmation_state="pending",
                result_summary=f"The pending confirmation is {request.status.value}; no provider action was attempted.",
                error_code=f"approval_{request.status.value}",
                database_path=database_path,
            )
        return f"That request is {request.status.value}; it cannot be executed again."
    if await _linked_user(discord_user_id, database_path) != user_id:
        await asyncio.to_thread(
            revoke_approval_request, approval_id, user_id, database_path=database_path
        )
        return "Your Discord link is no longer active. The request has been cancelled."

    signal = str(intent.payload["signal"])
    operation_details = next(
        (item for item in _ACTIONS.values() if item[0] == intent.operation and item[2] == signal),
        None,
    )
    if operation_details is None:
        return "That saved operation is not supported."
    _operation, required_permission, _signal = operation_details

    try:
        origin, token, credential_record = await _customer_connection(user_id, database_path)
        servers = await list_accessible_servers(origin, token)
        server = next(
            (item for item in servers if item.get("identifier") == intent.resource_id),
            None,
        )
        if server is None:
            raise CustomerPowerActionError("That server is no longer visible to your linked Pterodactyl account. No change was made.")
        permissions = await get_server_permissions(origin, token, intent.resource_id)
        if required_permission not in permissions:
            raise CustomerPowerActionError("Your Pterodactyl key no longer has permission for that operation. No change was made.")
        before = await get_server_resources(origin, token, intent.resource_id)
    except (CustomerPowerActionError, PterodactylError, RuntimeError, ValueError) as exc:
        await asyncio.to_thread(
            revoke_approval_request, approval_id, user_id, database_path=database_path
        )
        await _record(
            operation=intent.operation, status="rejected", user_id=user_id,
            discord_user_id=discord_user_id, action_ref=action_ref,
            server_identifier=intent.resource_id, confirmation_state="confirmed",
            result_summary="Pre-execution ownership or permission revalidation failed.",
            error_code="pre_execution_revalidation_failed",
            database_path=database_path,
        )
        return str(exc)

    expected_digest = intent.canonical_digest()
    try:
        await asyncio.to_thread(
            decide_approval_request, approval_id, user_id, approve=True,
            database_path=database_path,
        )
    except ApprovalError as exc:
        return str(exc)

    context = AuthorizationContext(
        requester_id=str(user_id),
        tenant_id=f"user:{user_id}",
        resource_tenant_id=f"user:{user_id}",
        provider_id="pterodactyl",
        resource_id=intent.resource_id,
        operation=intent.operation,
        operation_class=OperationClass.REVERSIBLE,
        required_capability="server_power",
        authenticated=await _linked_user(discord_user_id, database_path) == user_id,
        provider_healthy=True,
        provider_permission=required_permission in permissions,
        administrator_policy_allowed=_power_actions_enabled(),
        customer_consent_active=True,
        consent_required=True,
        matching_approval_digest=expected_digest,
    )
    capabilities = ProviderCapabilities(
        provider_id="pterodactyl",
        resource_id=intent.resource_id,
        supported=frozenset({"server_power"}) if required_permission in permissions else frozenset(),
    )
    decision = evaluate_policy(context, capabilities, intent)
    if not decision.allowed:
        await asyncio.to_thread(
            revoke_approval_request, approval_id, user_id, database_path=database_path
        )
        await _record(
            operation=intent.operation, status="rejected", user_id=user_id,
            discord_user_id=discord_user_id, action_ref=action_ref,
            server_identifier=intent.resource_id, confirmation_state="confirmed",
            result_summary="The final authorization policy denied the operation.",
            error_code=decision.reason,
            database_path=database_path,
        )
        return "I couldn't authorise that operation after the final checks. No change was made."

    latest_link = await _linked_user(discord_user_id, database_path)
    latest_credential = await asyncio.to_thread(
        get_hosting_client_credential, user_id, database_path=database_path
    )
    if (
        latest_link != user_id
        or latest_credential is None
        or latest_credential["panel_origin"] != credential_record["panel_origin"]
        or latest_credential["encrypted_token"] != credential_record["encrypted_token"]
        or not _power_actions_enabled()
    ):
        await asyncio.to_thread(
            revoke_approval_request, approval_id, user_id, database_path=database_path
        )
        await _record(
            operation=intent.operation, status="rejected", user_id=user_id,
            discord_user_id=discord_user_id, action_ref=action_ref,
            server_identifier=intent.resource_id, confirmation_state="confirmed",
            result_summary="The customer link, credential or administrator policy changed before execution.",
            error_code="trust_state_changed",
            database_path=database_path,
        )
        return "Your account connection or administrator permissions changed before execution. No server change was made."

    consumed = await asyncio.to_thread(
        consume_approval_request, approval_id, user_id, expected_digest,
        database_path=database_path,
    )
    if not consumed:
        return "That confirmation has expired or has already been used. No server change was made."

    await _record(
        operation=intent.operation, status="executing", user_id=user_id,
        discord_user_id=discord_user_id, action_ref=action_ref,
        server_identifier=intent.resource_id, confirmation_state="confirmed",
        result_summary="Final checks passed; sending one power signal to Pterodactyl.",
        database_path=database_path,
    )
    try:
        await send_server_power_signal(origin, token, intent.resource_id, signal)
    except PterodactylOutcomeUnknownError as exc:
        await _record(
            operation=intent.operation, status="failed", user_id=user_id,
            discord_user_id=discord_user_id, action_ref=action_ref,
            server_identifier=intent.resource_id, confirmation_state="confirmed",
            result_summary="The Panel response did not confirm whether the power operation was applied; manual status checking is required.",
            error_code="provider_outcome_unknown",
            verification_status="unverified",
            database_path=database_path,
        )
        return str(exc)
    except (PterodactylError, RuntimeError, ValueError) as exc:
        await _record(
            operation=intent.operation, status="failed", user_id=user_id,
            discord_user_id=discord_user_id, action_ref=action_ref,
            server_identifier=intent.resource_id, confirmation_state="confirmed",
            result_summary="Pterodactyl rejected or could not accept the server power operation.",
            error_code="provider_action_failed",
            verification_status="failed",
            database_path=database_path,
        )
        return str(exc)

    observed_state = "unknown"
    verified = False
    try:
        after = await get_server_resources(origin, token, intent.resource_id)
        observed_state = str(after["current_state"])
        if signal == "start":
            verified = observed_state in {"starting", "running"}
        elif signal == "stop":
            verified = observed_state in {"stopping", "offline"}
        else:
            verified = observed_state in {"starting", "stopping"} or (
                observed_state == "running" and before["current_state"] != "running"
            )
    except (PterodactylError, RuntimeError, ValueError, KeyError):
        verified = False

    summary = (
        f"Pterodactyl accepted the {signal} signal; the separate status check observed {observed_state}."
        if verified else
        f"Pterodactyl accepted the {signal} signal, but the separate status check could not yet verify the requested transition (observed {observed_state})."
    )
    await _record(
        operation=intent.operation, status="succeeded", user_id=user_id,
        discord_user_id=discord_user_id, action_ref=action_ref,
        server_identifier=intent.resource_id, confirmation_state="confirmed",
        result_summary=summary,
        verification_status="verified" if verified else "unverified",
        database_path=database_path,
    )
    if verified:
        return f"Done — Pterodactyl accepted the {signal} request for {server.get('name', 'your server')}, and the follow-up status check observed {observed_state}. Action reference: {action_ref}."
    return f"Pterodactyl accepted the {signal} request for {server.get('name', 'your server')}, but I couldn't yet verify the final state (currently reported as {observed_state}). Please check your panel. Action reference: {action_ref}."


async def handle_discord_power_action(
    *,
    user_id: int | None,
    discord_user_id: str,
    message: str,
    is_dm: bool,
    database_path: Path | None = None,
) -> str | None:
    """Handle only strict power/confirm/cancel commands in private Discord DMs."""
    database = database_path or get_database_path()
    confirm_match = _CONFIRM.fullmatch(message)
    cancel_match = _CANCEL.fullmatch(message)
    action = _parse_action(message)
    if confirm_match is None and cancel_match is None and action is None:
        return None
    if not is_dm:
        return "For privacy and safety, server power requests and confirmations must be sent to me in a private DM, not a shared channel."
    if user_id is None:
        return "Link your Orinoco account with /link in this DM before requesting or confirming changes to your hosted server."
    try:
        if confirm_match is not None:
            return await _confirm_power_action(
                user_id, discord_user_id, confirm_match.group(1).lower(),
                database_path=database,
            )
        if cancel_match is not None:
            return await _cancel_power_action(
                user_id, discord_user_id, cancel_match.group(1).lower(),
                database_path=database,
            )
        return await _request_power_action(
            user_id, discord_user_id, message, database_path=database
        )
    except Exception as exc:
        # Never expose a traceback, provider response or credential to Discord.
        import logging
        logging.getLogger("orinoco.hosting.actions").exception(
            "Discord customer power action failed (%s).", type(exc).__name__
        )
        return "I couldn't safely process that server action. No additional attempt was made; please contact Cymru Hosting if this continues."
