"""Strict, customer-scoped Pterodactyl Client API adapter."""

from __future__ import annotations

import math
import os

from orinoco.runtime_settings import get_runtime_setting
import re
from urllib.parse import urlsplit

import httpx

MAX_API_RESPONSE_BYTES = 512 * 1024


class PterodactylError(ValueError):
    """A safe, user-displayable provider error with no secret or response body."""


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
    if endpoint not in {"/api/client/account", "/api/client?per_page=100"} and not re.fullmatch(r"/api/client/servers/[A-Za-z0-9]{1,64}(?:/resources)?", endpoint):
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
                    raise PterodactylError("The Pterodactyl Client API key was rejected or lacks permission.")
                if response.status_code == 429:
                    raise PterodactylError("The Pterodactyl API is rate-limiting requests. Please try again shortly.")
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


async def validate_client_key(origin: str, token: str) -> None:
    """Validate a customer key using the authenticated Client API account endpoint."""
    payload = await _request_json(origin, token, "/api/client/account")
    if not isinstance(payload.get("attributes"), dict):
        raise PterodactylError("The Panel did not return a valid account response.")


async def list_accessible_servers(origin: str, token: str) -> list[dict[str, object]]:
    """Return a bounded, sanitised first page of servers accessible to this Client key."""
    payload = await _request_json(origin, token, "/api/client?per_page=100")
    data = payload.get("data")
    if not isinstance(data, list):
        raise PterodactylError("The Panel did not return a valid server list.")
    servers: list[dict[str, object]] = []
    for item in data[:100]:
        if not isinstance(item, dict) or not isinstance(item.get("attributes"), dict):
            continue
        attributes = item["attributes"]
        identifier = attributes.get("identifier")
        name = attributes.get("name")
        if not isinstance(identifier, str) or not identifier or len(identifier) > 64:
            continue
        if not isinstance(name, str):
            name = "Unnamed server"
        limits = attributes.get("limits") if isinstance(attributes.get("limits"), dict) else {}
        servers.append({
            "identifier": identifier,
            "name": name[:100],
            "node": str(attributes.get("node") or "")[:100],
            "limits": {
                key: limits.get(key)
                for key in ("memory", "swap", "disk", "io", "cpu")
                if isinstance(limits.get(key), (int, float))
            },
        })
    return servers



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
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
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
