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
MAX_SERVER_FILE_READ_BYTES = 16 * 1024
MAX_SERVERS_PER_PAGE = 100


class PterodactylError(ValueError):
    """A safe, user-displayable provider error with no secret or response body."""


class PterodactylAuthenticationError(PterodactylError):
    """The supplied Client API credential was rejected or lacks endpoint permission."""


class PterodactylRateLimitError(PterodactylError):
    """A safe rate-limit error retaining a bounded Retry-After delay for schedulers."""

    def __init__(self, retry_after_seconds: int | None = None) -> None:
        super().__init__("The Game Panel API is rate-limiting requests. Please try again shortly.")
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
        raise RuntimeError("The Game Game Panel URL must be an administrator-configured HTTPS URL.")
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
    server_logs_listing_endpoint = re.fullmatch(
        r"/api/client/servers/[A-Za-z0-9]{1,64}/files/list\?directory=%2[Ff]logs",
        endpoint,
    )
    server_websocket_endpoint = re.fullmatch(
        r"/api/client/servers/[A-Za-z0-9]{1,64}/websocket", endpoint
    )
    if endpoint != "/api/client/account" and not server_list_endpoint and not server_endpoint and not server_logs_listing_endpoint and not server_websocket_endpoint:
        raise PterodactylError("That Game Panel operation is not available.")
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
                    raise PterodactylError("The Game Panel redirected the API request; check the configured Game Panel URL.")
                if response.status_code in {401, 403}:
                    raise PterodactylAuthenticationError(
                        "The Game Panel Client API key was rejected or lacks permission."
                    )
                if response.status_code == 429:
                    raise PterodactylRateLimitError(_retry_after_seconds(response.headers.get("Retry-After")))
                if response.status_code < 200 or response.status_code >= 300:
                    raise PterodactylError("The Game Panel API request failed. Check Game Panel availability and configuration.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_API_RESPONSE_BYTES:
                        raise PterodactylError("The Game Panel API response was too large to process safely.")
                    body.extend(chunk)
    except PterodactylError:
        raise
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Game Panel.") from None
    try:
        payload = httpx.Response(200, content=bytes(body)).json()
    except ValueError:
        raise PterodactylError("The Game Panel returned an invalid response.") from None
    if not isinstance(payload, dict):
        raise PterodactylError("The Game Panel returned an invalid response.")
    return payload



async def get_server_file_contents(
    origin: str,
    token: str,
    identifier: str,
    file_path: str,
) -> str:
    """Read only the allowlisted Minecraft startup log, bounded to its first 16 KiB.

    This is a read-only Client API request. Arbitrary paths, redirects, binary
    responses and oversized in-memory reads are rejected; callers must first
    revalidate the selected server against the authenticated inventory.
    """
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    if file_path != "/logs/latest.log":
        raise PterodactylError("That server file is not available for version inspection.")
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise PterodactylError("The configured Game Panel URL must use HTTPS.")
    listing = await _request_json(
        origin, token,
        f"/api/client/servers/{identifier}/files/list?directory=%2Flogs",
    )
    entries = listing.get("data")
    if not isinstance(entries, list):
        raise PterodactylError("The startup log file listing is invalid.")
    matches = [
        item.get("attributes")
        for item in entries
        if isinstance(item, dict)
        and isinstance(item.get("attributes"), dict)
        and item["attributes"].get("name") == "latest.log"
    ]
    if len(matches) != 1:
        raise PterodactylError("The Minecraft startup log is not available.")
    metadata = matches[0]
    size = metadata.get("size")
    if (
        metadata.get("is_file") is not True
        or metadata.get("is_symlink") is not False
        or metadata.get("mimetype") != "text/plain"
        or isinstance(size, bool)
        or not isinstance(size, int)
        or size < 0
    ):
        raise PterodactylError("The Minecraft startup log is not a regular text file.")
    endpoint = f"{origin}/api/client/servers/{identifier}/files/contents"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "text/plain",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(8.0, connect=4.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            async with client.stream(
                "GET", endpoint, headers=headers, params={"file": file_path}
            ) as response:
                if response.is_redirect:
                    raise PterodactylError("The Game Panel redirected the file request; check the configured Game Panel URL.")
                if response.status_code in {401, 403}:
                    raise PterodactylAuthenticationError(
                        "The Game Panel Client API key was rejected or lacks file-read permission."
                    )
                if response.status_code == 429:
                    raise PterodactylRateLimitError(_retry_after_seconds(response.headers.get("Retry-After")))
                if response.status_code < 200 or response.status_code >= 300:
                    raise PterodactylError("The startup log is unavailable through the Game Panel file API.")
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().casefold()
                if content_type != "text/plain":
                    raise PterodactylError("The Game Panel returned a non-text file response.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    remaining = MAX_SERVER_FILE_READ_BYTES - len(body)
                    if remaining <= 0:
                        break
                    body.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        break
    except PterodactylError:
        raise
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not read the selected server startup log.") from None
    try:
        return bytes(body).decode("utf-8")
    except UnicodeDecodeError:
        raise PterodactylError("The startup log is not valid UTF-8 text.") from None


async def get_client_account(origin: str, token: str) -> dict[str, str]:
    """Return the authenticated Panel account identity for a customer Client API key."""
    if not isinstance(token, str) or not token.startswith("ptlc_") or len(token) > 512:
        raise PterodactylAuthenticationError(
            "Enter a Game Panel Client API key beginning with ptlc_."
        )
    payload = await _request_json(origin, token, "/api/client/account")
    attributes = payload.get("attributes")
    if not isinstance(attributes, dict):
        raise PterodactylError("The Game Panel did not return a valid account response.")
    account_id = attributes.get("id")
    username = attributes.get("username")
    if (
        isinstance(account_id, bool)
        or not isinstance(account_id, int)
        or account_id < 1
        or not isinstance(username, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,31}", username)
    ):
        raise PterodactylError("The Game Panel did not return a valid account identity.")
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
            raise PterodactylError("The Game Panel omitted pagination details for a full server page.")
        return 1
    if not isinstance(meta, dict):
        raise PterodactylError("The Game Panel returned invalid server pagination details.")
    pagination = meta.get("pagination")
    if pagination is None:
        data = payload.get("data")
        if isinstance(data, list) and len(data) >= MAX_SERVERS_PER_PAGE:
            raise PterodactylError("The Game Panel omitted pagination details for a full server page.")
        return 1
    if not isinstance(pagination, dict):
        raise PterodactylError("The Game Panel returned invalid server pagination details.")
    current_page = pagination.get("current_page")
    if (
        expected_page is not None
        and current_page is not None
        and (isinstance(current_page, bool) or current_page != expected_page)
    ):
        raise PterodactylError("The Game Panel returned an inconsistent server page. Please retry.")
    total_pages = pagination.get("total_pages", 1)
    if isinstance(total_pages, bool) or not isinstance(total_pages, int) or total_pages < 1:
        raise PterodactylError("The Game Panel returned invalid server pagination details.")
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
        "control.start", "control.stop", "control.restart", "websocket.connect",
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
            raise PterodactylError("The Game Panel server list changed during pagination. Please retry.")
        data = payload.get("data")
        if not isinstance(data, list) or len(data) > MAX_SERVERS_PER_PAGE:
            raise PterodactylError("The Game Panel did not return a valid server page.")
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


async def get_server_websocket_credentials(
    origin: str, token: str, identifier: str
) -> dict[str, str]:
    """Return short-lived socket credentials only after fresh exact-server permission validation."""
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    try:
        parsed_origin = urlsplit(origin) if isinstance(origin, str) and len(origin) <= 512 else None
        origin_port = parsed_origin.port if parsed_origin is not None else None
    except ValueError:
        raise PterodactylError("The configured Game Panel connection is invalid.") from None
    if (
        parsed_origin is None
        or parsed_origin.scheme != "https"
        or not parsed_origin.hostname
        or parsed_origin.username is not None
        or parsed_origin.password is not None
        or parsed_origin.query
        or parsed_origin.fragment
        or origin_port not in (None, 443)
        or not isinstance(token, str)
        or not token.startswith("ptlc_")
        or len(token) > 512
    ):
        raise PterodactylError("The configured Game Panel connection is invalid.")
    servers = await list_accessible_servers(origin, token)
    matching = [
        item for item in servers
        if isinstance(item, dict) and item.get("identifier") == identifier
    ]
    if len(matching) != 1 or "websocket.connect" not in matching[0].get("permissions", []):
        raise PterodactylAuthenticationError(
            "The linked Game Panel account does not have console WebSocket permission for this server."
        )
    payload = await _request_json(
        origin, token, f"/api/client/servers/{identifier}/websocket"
    )
    data = payload.get("data")
    if isinstance(data, dict) and isinstance(data.get("attributes"), dict):
        data = data["attributes"]
    if not isinstance(data, dict):
        data = payload.get("attributes")
    if not isinstance(data, dict):
        raise PterodactylError("The Game Panel returned invalid console connection details.")
    socket_url = data.get("socket")
    socket_token = data.get("token")
    try:
        parsed_socket = urlsplit(socket_url) if isinstance(socket_url, str) and len(socket_url) <= 2048 else None
        socket_port = parsed_socket.port if parsed_socket is not None else None
    except ValueError:
        raise PterodactylError("The Game Panel returned invalid console connection details.") from None
    if (
        parsed_socket is None
        or parsed_socket.scheme != "wss"
        or not parsed_socket.hostname
        or parsed_socket.username is not None
        or parsed_socket.password is not None
        or parsed_socket.fragment
        or parsed_socket.query
        or not re.fullmatch(r"/api/servers/[A-Za-z0-9-]{1,64}/ws", parsed_socket.path)
        or socket_port not in (None, 443)
        or not isinstance(socket_token, str)
        or not 16 <= len(socket_token) <= 4096
        or any(ord(char) < 0x20 for char in socket_token)
    ):
        raise PterodactylError("The Game Panel returned invalid console connection details.")
    return {"socket": socket_url, "token": socket_token}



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
        raise PterodactylError("The Game Panel did not return valid server details.")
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
    # Pterodactyl 1.x Client EggTransformer exposes only uuid and name.
    # Numeric Egg IDs and author/maintainer are not available through this API.
    egg_uuid = egg_attributes.get("uuid")
    egg_name = egg_attributes.get("name")
    if (
        not isinstance(egg_uuid, str)
        or not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", egg_uuid)
        or not isinstance(egg_name, str)
        or not egg_name.strip()
    ):
        return None
    clean_name = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", egg_name)).strip()
    if not clean_name or len(clean_name) > 120:
        return None
    return {"uuid": egg_uuid.lower(), "name": clean_name}


async def get_server_resources(origin: str, token: str, identifier: str) -> dict[str, object]:
    """Return a small, sanitised resource snapshot for a validated Client API server ID."""
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    payload = await _request_json(
        origin, token, f"/api/client/servers/{identifier}/resources"
    )
    attributes = payload.get("attributes")
    if not isinstance(attributes, dict):
        raise PterodactylError("The Game Panel did not return valid server resource data.")
    raw_resources = attributes.get("resources")
    if not isinstance(raw_resources, dict):
        raise PterodactylError("The Game Panel did not return valid server resource data.")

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
        raise PterodactylError("The Game Panel did not return server allocation data.")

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



async def _request_backup_api(
    origin: str,
    token: str,
    identifier: str,
    *,
    method: str,
    backup_uuid: str | None = None,
    name: str | None = None,
) -> dict:
    """Call only the fixed Pterodactyl backup endpoints with bounded responses."""
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
        raise PterodactylError("That server identifier is invalid.")
    if not isinstance(token, str) or not token or len(token) > 512:
        raise PterodactylError("The Game Panel Client API key is invalid.")
    parsed = urlsplit(origin) if isinstance(origin, str) else None
    if (
        parsed is None or parsed.scheme != "https" or not parsed.hostname
        or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment
    ):
        raise PterodactylError("The configured Game Panel URL must use HTTPS.")
    if method not in {"GET", "POST", "DELETE"}:
        raise PterodactylError("That Game Panel backup operation is not available.")
    if method == "DELETE":
        if not isinstance(backup_uuid, str) or not re.fullmatch(
            r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
            backup_uuid,
        ):
            raise PterodactylError("That backup identifier is invalid.")
    elif backup_uuid is not None:
        raise PterodactylError("That Game Panel backup operation is not available.")
    if method == "POST" and (
        not isinstance(name, str) or not name.strip() or len(name.strip()) > 80
        or any(ord(char) < 32 for char in name)
    ):
        raise PterodactylError("The backup name is invalid.")
    if method != "POST" and name is not None:
        raise PterodactylError("That Game Panel backup operation is not available.")

    endpoint = f"/api/client/servers/{identifier}/backups"
    if method == "DELETE":
        endpoint += f"/{backup_uuid}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "Application/vnd.pterodactyl.v1+json",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=4.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            async with client.stream(
                method, origin + endpoint, headers=headers,
                json={"name": name.strip()} if method == "POST" else None,
            ) as response:
                if response.is_redirect:
                    raise PterodactylError("The Game Panel redirected the backup request; check the configured Game Panel URL.")
                if response.status_code in {401, 403}:
                    raise PterodactylAuthenticationError("The Game Panel Client API key lacks backup permission for this server.")
                if response.status_code == 429:
                    raise PterodactylRateLimitError(_retry_after_seconds(response.headers.get("Retry-After")))
                expected = {"GET": {200}, "POST": {200, 201, 202}, "DELETE": {200, 202, 204}}[method]
                if response.status_code not in expected:
                    raise PterodactylError("The Game Panel rejected the backup operation. Check backup limits and Client API permissions.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_API_RESPONSE_BYTES:
                        raise PterodactylError("The Game Panel backup response was too large to process safely.")
                    body.extend(chunk)
    except PterodactylError:
        raise
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Game Panel.") from None
    if method == "DELETE" and not body:
        return {}
    try:
        payload = httpx.Response(200, content=bytes(body)).json()
    except ValueError:
        raise PterodactylError("The Game Panel returned an invalid backup response.") from None
    if not isinstance(payload, dict):
        raise PterodactylError("The Game Panel returned an invalid backup response.")
    return payload


def _validated_backup_attributes(item: object) -> dict[str, object] | None:
    """Return only bounded, validated backup metadata from a provider record."""
    if not isinstance(item, dict) or not isinstance(item.get("attributes"), dict):
        return None
    attributes = item["attributes"]
    backup_uuid = attributes.get("uuid")
    name = attributes.get("name")
    created_at = attributes.get("created_at")
    size = attributes.get("bytes")
    status = attributes.get("status")
    if (
        not isinstance(backup_uuid, str)
        or not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", backup_uuid)
        or not isinstance(name, str) or len(name) > 80
        or not isinstance(created_at, str) or len(created_at) > 40
        or isinstance(size, bool) or not isinstance(size, int) or size < 0
        or status not in {"in_progress", "completed", "failed"}
    ):
        return None
    return {
        "uuid": backup_uuid,
        "name": name,
        "created_at": created_at,
        "bytes": size,
        "status": status,
        "is_successful": attributes.get("is_successful") is True,
        "is_locked": attributes.get("is_locked") is True,
    }


async def list_server_backups(origin: str, token: str, identifier: str) -> list[dict[str, object]]:
    """List validated backups for a freshly re-authorised customer server."""
    payload = await _request_backup_api(origin, token, identifier, method="GET")
    data = payload.get("data")
    if not isinstance(data, list) or len(data) > 500:
        raise PterodactylError("The Game Panel returned an invalid backup inventory.")
    backups = [_validated_backup_attributes(item) for item in data]
    if any(item is None for item in backups):
        raise PterodactylError("The Game Panel returned invalid backup metadata.")
    return sorted(backups, key=lambda item: str(item["created_at"]))


async def create_server_backup(
    origin: str, token: str, identifier: str, *, name: str
) -> dict[str, object]:
    """Request a backup; callers must poll and verify completion before proceeding."""
    payload = await _request_backup_api(
        origin, token, identifier, method="POST", name=name
    )
    backup = _validated_backup_attributes(payload.get("attributes", payload.get("data")))
    if backup is None:
        raise PterodactylError("The Game Panel did not return a valid backup record.")
    return backup


async def delete_server_backup(
    origin: str, token: str, identifier: str, backup_uuid: str, *, customer_confirmed: bool
) -> None:
    """Delete one exact backup only after explicit customer confirmation.

    The caller must re-list the same customer's server backups immediately
    before deletion and confirm this UUID is still the oldest unlocked backup.
    """
    if customer_confirmed is not True:
        raise PterodactylError("Customer confirmation is required before deleting a backup.")
    payload = await _request_backup_api(
        origin, token, identifier, method="DELETE", backup_uuid=backup_uuid
    )
    if payload:
        # A provider may return metadata; it is intentionally not trusted as proof
        # that deletion succeeded. The caller must refresh the backup inventory.
        return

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
        raise PterodactylError("That Game Panel power operation is not available.")
    if not isinstance(token, str) or not token or len(token) > 512:
        raise PterodactylError("The Game Panel Client API key is invalid.")
    if not isinstance(origin, str):
        raise PterodactylError("The configured Game Panel URL is invalid.")
    parsed_origin = urlsplit(origin)
    if (
        parsed_origin.scheme != "https"
        or not parsed_origin.hostname
        or parsed_origin.username is not None
        or parsed_origin.password is not None
        or parsed_origin.query
        or parsed_origin.fragment
    ):
        raise PterodactylError("The configured Game Panel URL must use HTTPS.")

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
                        "The Game Panel redirected the power request; check the configured Game Panel URL."
                    )
                if response.status_code in {401, 403}:
                    raise PterodactylError(
                        "The Game Panel Client API key lacks permission for this server action."
                    )
                if response.status_code == 429:
                    raise PterodactylRateLimitError(
                        _retry_after_seconds(response.headers.get("Retry-After"))
                    )
                if response.status_code not in {200, 202, 204}:
                    raise PterodactylError(
                        "The Game Panel rejected the server action. Check the server state and Client API permissions."
                    )
                body_size = 0
                async for chunk in response.aiter_bytes():
                    body_size += len(chunk)
                    if body_size > MAX_API_RESPONSE_BYTES:
                        raise PterodactylError(
                            "The Game Panel returned an oversized power-action response."
                        )
    except PterodactylError:
        raise
    except (httpx.HTTPError, OSError):
        raise PterodactylError(
            "Orinoco could not reach the configured Game Panel."
        ) from None
