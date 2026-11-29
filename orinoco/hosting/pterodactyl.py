"""Strict, customer-scoped Pterodactyl Client API adapter."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import httpx

MAX_API_RESPONSE_BYTES = 512 * 1024


class PterodactylError(ValueError):
    """A safe, user-displayable provider error with no secret or response body."""


def configured_panel_origin() -> str:
    """Return the operator-configured HTTPS Panel origin; customers cannot choose it."""
    raw = os.environ.get("ORINOCO_PTERODACTYL_URL", "").strip().rstrip("/")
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
    if endpoint not in {"/api/client/account", "/api/client?per_page=100"}:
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
