"""Minimal operator-owned Pterodactyl Application API identity verifier.

This adapter is intentionally separate from the customer Client API adapter.
It exposes only the single-user read needed to cross-check a Client API identity.
"""
from __future__ import annotations

import re

import httpx

from orinoco.operator_credentials import get_operator_secret
from orinoco.hosting.pterodactyl import configured_panel_origin, PterodactylError

MAX_RESPONSE_BYTES = 128 * 1024


class ApplicationAPIConfigurationError(RuntimeError):
    """The operator-owned Application API credential or Panel configuration is unusable."""


def configured_operator_panel_origin() -> str:
    """Return the configured Panel origin or classify it as an operator-side failure."""
    try:
        return configured_panel_origin()
    except RuntimeError:
        raise ApplicationAPIConfigurationError(
            "The administrator Pterodactyl Panel URL is not configured correctly."
        ) from None


async def verify_application_user_identity(account_id: str, username: str) -> bool:
    """Cross-check a customer-authenticated identity using the operator Application API key."""
    if not re.fullmatch(r"[1-9][0-9]{0,19}", str(account_id)):
        return False
    expected_username = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,31}", expected_username):
        return False
    try:
        token = get_operator_secret("pterodactyl_application_api_key")
    except RuntimeError:
        raise ApplicationAPIConfigurationError(
            "The administrator Pterodactyl Application API key cannot be decrypted."
        ) from None
    if not token:
        raise ApplicationAPIConfigurationError(
            "The administrator Pterodactyl Application API key is not configured."
        )
    if not isinstance(token, str) or not token.startswith("ptla_") or len(token) > 512:
        raise ApplicationAPIConfigurationError(
            "The saved administrator key must be a Pterodactyl Application API key beginning with ptla_."
        )
    origin = configured_operator_panel_origin()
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
                "GET", f"{origin}/api/application/users/{account_id}", headers=headers
            ) as response:
                if response.is_redirect:
                    raise PterodactylError("The Panel redirected the administrator API request.")
                if response.status_code in {401, 403}:
                    raise ApplicationAPIConfigurationError(
                        "The administrator Application API key was rejected or lacks user-read permission."
                    )
                if response.status_code == 404:
                    return False
                if response.status_code < 200 or response.status_code >= 300:
                    raise PterodactylError("The Panel administrator API request failed.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise PterodactylError("The Panel administrator API response was too large.")
                    body.extend(chunk)
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Pterodactyl Panel.") from None
    try:
        payload = httpx.Response(200, content=bytes(body)).json()
        attributes = payload.get("attributes") if isinstance(payload, dict) else None
    except ValueError:
        raise PterodactylError("The Panel returned an invalid administrator API response.") from None
    if not isinstance(attributes, dict):
        raise PterodactylError("The Panel returned an invalid administrator account response.")
    returned_id = attributes.get("id")
    returned_username = attributes.get("username")
    return (
        not isinstance(returned_id, bool)
        and str(returned_id) == str(account_id)
        and isinstance(returned_username, str)
        and returned_username.strip().lower() == expected_username
    )
