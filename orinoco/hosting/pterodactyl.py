"""Strict, customer-scoped Pterodactyl Client API adapter."""

from __future__ import annotations

import math
import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

from orinoco.runtime_settings import get_runtime_setting

MAX_API_RESPONSE_BYTES = 512 * 1024
MAX_SERVER_LIST_PAGES = 20
MAX_SERVERS_PER_PAGE = 100


class PterodactylError(ValueError):
    """A safe, user-displayable provider error with no secret or response body."""


class PterodactylAuthenticationError(PterodactylError):
    """The supplied Client API credential was rejected or lacks endpoint permission."""


class PterodactylRateLimitError(PterodactylError):
    """A safe rate-limit error retaining a bounded Retry-After delay for schedulers."""

    def __init__(self, retry_after_seconds: int | None = None) -> None:
        super().__init__("The Pterodactyl API is rate-limiting requests. Please try again shortly.")
        self.retry_after_seconds = retry_after_seconds


def _retry_after_seconds(value: str | None, *, now: datetime | None = None) -> int | None:
    """Parse Retry-After seconds or an HTTP date, bounded to one hour."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        delay = int(raw)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            return None
        delay = math.ceil((retry_at - current.astimezone(timezone.utc)).total_seconds())
    return max(1, min(3600, delay))


def configured_panel_origin() -> str:
    """Return the operator-configured HTTPS Panel origin; customers cannot choose it."""
    raw = str(get_runtime_setting("hosting.panel_url")).strip().rstrip("/")
    parsed = urlsplit(raw)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("The Pterodactyl Panel URL must be an administrator-configured HTTPS URL.")
    return raw


async def _request_json(origin: str, token: str, endpoint: str) -> dict:
    """Call only a fixed Client API path; do not follow redirects or trust proxy env vars."""
    server_list_endpoint = re.fullmatch(
        r"/api/client\?per_page=100(?:&page=(?:[1-9]|1[0-9]|20))?",
        endpoint,
    )
    server_endpoint = re.fullmatch(
        r"/api/client/servers/[A-Za-z0-9]{1,64}(?:/resources|\?include=egg)?",
        endpoint,
    )
    if endpoint != "/api/client/account" and not server_list_endpoint and not server_endpoint:
        raise PterodactylError("That Pterodactyl operation is not available.")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "Application/vnd.pterodactyl.v1+json",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(8.0, connect=4.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            async with client.stream("GET", origin + endpoint, headers=headers) as response:
                if response.is_redirect:
                    raise PterodactylError("The Panel redirected the API request; check the configured Panel URL.")
                if response.status_code in {401, 403}:
                    raise PterodactylAuthenticationError(
                        "The Pterodactyl Client API key was rejected or lacks permission."
                    )
                if response.status_code == 429:
                    raise PterodactylRateLimitError(_retry_after_seconds(response.headers.get("Retry-After")))
                if response.status_code < 200 or response.status_code >= 300:
                    raise PterodactylError("The Pterodactyl API request failed. Check Panel availability and configuration.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_API_RESPONSE_BYTES:
                        raise PterodactylError("The Pterodactyl API response was too large to process safely.")
                    body.extend(chunk)
    except PterodactylError:
        raise
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Pterodactyl Panel.") from None
    try:
        payload = httpx.Response(200, content=bytes(body)).json()
    except ValueError:
        raise PterodactylError("The Pterodactyl Panel returned an invalid response.") from None
    if not isinstance(payload, dict):
        raise PterodactylError("The Pterodactyl Panel returned an invalid response.")
    return payload


async def get_client_account(origin: str, token: str) -> dict[str, str]:
    """Return the authenticated Panel account identity for a customer Client API key."""
    if not isinstance(token, str) or not token.startswith("ptlc_") or len(token) > 512:
        raise PterodactylAuthenticationError(
            "Enter a Pterodactyl Client API key beginning with ptlc_."
        )
    payload = await _request_json(origin, token, "/api/client/account")
    attributes = payload.get("attributes")
    if not isinstance(attributes, dict):
        raise PterodactylError("The Panel did not return a valid account response.")
    account_id = attributes.get("id")
    username = attributes.get("username")
    if (
        isinstance(account_id, bool)
        or not isinstance(account_id, int)
        or account_id < 1
        or not isinstance(username, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,31}", username)
    ):
        raise PterodactylError("The Panel did not return a valid account identity.")
    return {"id": str(account_id), "username": username.strip().lower()}


async def validate_client_key(origin: str, token: str) -> None:
    """Validate a customer key using the authenticated Client API account endpoint."""
    await get_client_account(origin, token)


def _server_list_total_pages(payload: dict, *, expected_page: int | None = None) -> int:
    """Read and validate Pterodactyl pagination metadata without trusting provider values."""
    meta = payload.get("meta")
    if meta is None:
        data = payload.get("data")
        if isinstance(data, list) and len(data) >= MAX_SERVERS_PER_PAGE:
            raise PterodactylError("The Panel omitted pagination details for a full server page.")
        return 1
    if not isinstance(meta, dict):
        raise PterodactylError("The Panel returned invalid server pagination details.")
    pagination = meta.get("pagination")
    if pagination is None:
        data = payload.get("data")
        if isinstance(data, list) and len(data) >= MAX_SERVERS_PER_PAGE:
            raise PterodactylError("The Panel omitted pagination details for a full server page.")
        return 1
    if not isinstance(pagination, dict):
        raise PterodactylError("The Panel returned invalid server pagination details.")
    current_page = pagination.get("current_page")
    if (
        expected_page is not None
        and current_page is not None
        and (isinstance(current_page, bool) or current_page != expected_page)
    ):
        raise PterodactylError("The Panel returned an inconsistent server page. Please retry.")
    total_pages = pagination.get("total_pages", 1)
    if isinstance(total_pages, bool) or not isinstance(total_pages, int) or total_pages < 1:
        raise PterodactylError("The Panel returned invalid server pagination details.")
    if total_pages > MAX_SERVER_LIST_PAGES:
        raise PterodactylError(
            "This Panel account has more servers than Orinoco can safely list in one refresh."
        )
    return total_pages


def _sanitise_server(item: object) -> dict[str, object] | None:
    """Convert one untrusted Panel server record into bounded display metadata."""
    if not isinstance(item, dict) or not isinstance(item.get("attributes"), dict):
        return None
    attributes = item["attributes"]
    identifier = attributes.get("identifier")
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        return None

    name = attributes.get("name")
    if not isinstance(name, str):
        name = "Unnamed server"
    name = re.sub(r"[\x00-\x1f\x7f]+", " ", name).strip() or "Unnamed server"
    node = attributes.get("node")
    if not isinstance(node, str):
        node = ""
    limits = attributes.get("limits") if isinstance(attributes.get("limits"), dict) else {}
    safe_limits: dict[str, int | float] = {}
    for key in ("memory", "swap", "disk", "io", "cpu"):
        value = limits.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)):
            safe_limits[key] = value
    # The server-list endpoint exposes ownership as attributes.server_owner.
    # The single-server details endpoint exposes it as meta.is_server_owner.
    # The list response's top-level meta is pagination metadata, not per-server
    # permissions, so accept both documented ownership locations.
    meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
    is_server_owner = (
        attributes.get("server_owner") is True
        or meta.get("is_server_owner") is True
    )
    raw_permissions = meta.get("user_permissions")
    allowed_permissions = {
        "control.start", "control.stop", "control.restart",
    }
    # Pterodactyl marks the account owner independently from the effective
    # permission list. Some Panel/API responses omit user_permissions for an
    # owner, so the authoritative owner flag must also grant Orinoco's narrow
    # supported power controls. Never expose the destructive kill capability.
    if is_server_owner or (
        isinstance(raw_permissions, list) and "*" in raw_permissions
    ):
        permissions = sorted(allowed_permissions)
    elif isinstance(raw_permissions, list):
        permissions = sorted(
            value for value in raw_permissions
            if isinstance(value, str) and value in allowed_permissions
        )
    else:
        permissions = []
    return {
        "identifier": identifier,
        "name": name[:100],
        "node": node[:100],
        "limits": safe_limits,
        "is_server_owner": is_server_owner,
        "permissions": permissions,
        # Safe permission-shape diagnostics; never retain or expose raw Panel data.
        "permission_diagnostics": {
            "meta_present": isinstance(item.get("meta"), dict),
            "owner_flag_present": "is_server_owner" in meta,
            "owner_flag_value": is_server_owner,
            "user_permissions_present": "user_permissions" in meta,
            "user_permissions_is_list": isinstance(raw_permissions, list),
            "user_permissions_count": len(raw_permissions) if isinstance(raw_permissions, list) else 0,
        },
    }


async def list_accessible_servers(origin: str, token: str) -> list[dict[str, object]]:
    """Return a bounded, sanitised listing across all supported Client API pages."""
    first_page = await _request_json(origin, token, "/api/client?per_page=100")
    total_pages = _server_list_total_pages(first_page, expected_page=1)
    servers: list[dict[str, object]] = []
    seen: set[str] = set()

    for page_number in range(1, total_pages + 1):
        payload = first_page if page_number == 1 else await _request_json(
            origin, token, f"/api/client?per_page=100&page={page_number}"
        )
        if page_number > 1 and _server_list_total_pages(payload, expected_page=page_number) != total_pages:
            raise PterodactylError("The Panel server list changed during pagination. Please retry.")
        data = payload.get("data")
        if not isinstance(data, list) or len(data) > MAX_SERVERS_PER_PAGE:
            raise PterodactylError("The Panel did not return a valid server page.")
        for item in data:
            server = _sanitise_server(item)
            if server is None:
                continue
            identifier = str(server["identifier"])
            if identifier in seen:
                continue
            seen.add(identifier)
            servers.append(server)
    return servers



async def get_server_egg(origin: str, token: str, identifier: str) -> dict[str, str] | None:
    """Return verified Egg identity from a server the customer's Client API key can access.

    The detail request is deliberately scoped to one validated server and asks only
    for the read-only Egg relationship. Missing or malformed relationship data is
    represented as unknown; callers must not infer an Egg from the server name.
    """
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    payload = await _request_json(
        origin, token, f"/api/client/servers/{identifier}?include=egg"
    )
    attributes = payload.get("attributes")
    if not isinstance(attributes, dict):
        raise PterodactylError("The Panel did not return valid server details.")
    relationships = attributes.get("relationships")
    relationship = relationships.get("egg") if isinstance(relationships, dict) else None
    if not isinstance(relationship, dict):
        return None
    # Pterodactyl's Fractal relationship may expose attributes directly or
    # wrap them in a data object depending on Panel/API version.
    egg_attributes = relationship.get("attributes")
    if not isinstance(egg_attributes, dict):
        data = relationship.get("data")
        egg_attributes = data.get("attributes") if isinstance(data, dict) else None
    if not isinstance(egg_attributes, dict):
        return None
    egg_id = egg_attributes.get("id")
    egg_name = egg_attributes.get("name")
    egg_author = egg_attributes.get("author")
    if (
        isinstance(egg_id, bool)
        or not (isinstance(egg_id, int) or (isinstance(egg_id, str) and egg_id.isdigit()))
        or int(egg_id) < 1
        or not isinstance(egg_name, str)
        or not egg_name.strip()
    ):
        return None
    clean_name = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", egg_name)).strip()
    if not clean_name or len(clean_name) > 120:
        return None
    result = {"id": str(int(egg_id)), "name": clean_name}
    if isinstance(egg_author, str) and egg_author.strip() and len(egg_author.strip()) <= 120:
        result["author"] = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", egg_author)).strip()
    return result


async def get_server_resources(origin: str, token: str, identifier: str) -> dict[str, object]:
    """Return a small, sanitised resource snapshot for a validated Client API server ID."""
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    payload = await _request_json(
        origin, token, f"/api/client/servers/{identifier}/resources"
    )
    attributes = payload.get("attributes")
    if not isinstance(attributes, dict):
        raise PterodactylError("The Panel did not return valid server resource data.")
    raw_resources = attributes.get("resources")
    if not isinstance(raw_resources, dict):
        raise PterodactylError("The Panel did not return valid server resource data.")

    resources: dict[str, int | float] = {}
    for key in (
        "memory_bytes",
        "cpu_absolute",
        "disk_bytes",
        "network_rx_bytes",
        "network_tx_bytes",
        "uptime",
    ):
        value = raw_resources.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)):
            resources[key] = value

    state = attributes.get("current_state")
    if not isinstance(state, str) or state not in {
        "running", "starting", "stopping", "offline"
    }:
        state = "unknown"
    return {"current_state": state, "resources": resources}


async def get_server_allocations(
    origin: str, token: str, identifier: str
) -> list[dict[str, object]]:
    """Return bounded IP-literal allocations from a server visible to this Client key.

    This is metadata only: callers must still apply operator endpoint policy,
    resolve/pin targets safely, and enforce network restrictions before connecting.
    """
    import ipaddress

    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    payload = await _request_json(
        origin, token, f"/api/client/servers/{identifier}"
    )
    attributes = payload.get("attributes")
    relationships = attributes.get("relationships") if isinstance(attributes, dict) else None
    allocations = relationships.get("allocations") if isinstance(relationships, dict) else None
    data = allocations.get("data") if isinstance(allocations, dict) else None
    if not isinstance(data, list):
        raise PterodactylError("The Panel did not return server allocation data.")

    result: list[dict[str, object]] = []
    for item in data[:32]:
        if not isinstance(item, dict) or not isinstance(item.get("attributes"), dict):
            continue
        allocation = item["attributes"]
        raw_ip = allocation.get("ip")
        port = allocation.get("port")
        if not isinstance(raw_ip, str) or len(raw_ip) > 64:
            continue
        try:
            address = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            continue
        result.append({
            "ip": str(address),
            "port": port,
            "is_default": allocation.get("is_default") is True,
            "operator_approval_required": True,
        })
    return result


async def send_server_power_signal(
    origin: str,
    token: str,
    identifier: str,
    signal: str,
) -> None:
    """Send one narrowly allowlisted Client API power signal to a validated server.

    Callers must freshly resolve the identifier from the same customer's
    authenticated server inventory and verify the matching user permission.
    Arbitrary endpoints, payloads and the destructive `kill` signal are not
    exposed by this adapter.
    """
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    if not isinstance(signal, str) or signal not in {"start", "stop", "restart"}:
        raise PterodactylError("That Pterodactyl power operation is not available.")
    if not isinstance(token, str) or not token or len(token) > 512:
        raise PterodactylError("The Pterodactyl Client API key is invalid.")
    if not isinstance(origin, str):
        raise PterodactylError("The configured Pterodactyl Panel URL is invalid.")
    parsed_origin = urlsplit(origin)
    if (
        parsed_origin.scheme != "https"
        or not parsed_origin.hostname
        or parsed_origin.username is not None
        or parsed_origin.password is not None
        or parsed_origin.query
        or parsed_origin.fragment
    ):
        raise PterodactylError("The configured Pterodactyl Panel URL must use HTTPS.")

    endpoint = f"/api/client/servers/{identifier}/power"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "Application/vnd.pterodactyl.v1+json",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(8.0, connect=4.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            async with client.stream(
                "POST",
                origin + endpoint,
                headers=headers,
                json={"signal": signal},
            ) as response:
                if response.is_redirect:
                    raise PterodactylError(
                        "The Panel redirected the power request; check the configured Panel URL."
                    )
                if response.status_code in {401, 403}:
                    raise PterodactylError(
                        "The Pterodactyl Client API key lacks permission for this server action."
                    )
                if response.status_code == 429:
                    raise PterodactylRateLimitError(
                        _retry_after_seconds(response.headers.get("Retry-After"))
                    )
                if response.status_code not in {200, 202, 204}:
                    raise PterodactylError(
                        "The Panel rejected the server action. Check the server state and Client API permissions."
                    )
                body_size = 0
                async for chunk in response.aiter_bytes():
                    body_size += len(chunk)
                    if body_size > MAX_API_RESPONSE_BYTES:
                        raise PterodactylError(
                            "The Panel returned an oversized power-action response."
                        )
    except PterodactylError:
        raise
    except (httpx.HTTPError, OSError):
        raise PterodactylError(
            "Orinoco could not reach the configured Pterodactyl Panel."
        ) from None
