"""Minimal operator-owned Pterodactyl Application API identity verifier.

This adapter is intentionally separate from the customer Client API adapter.
It exposes only the single-user read needed to cross-check a Client API identity.
"""
from __future__ import annotations

import re

import httpx

from orinoco.operator_credentials import get_operator_secret
from orinoco.hosting.pterodactyl import configured_panel_origin, PterodactylError

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_LIST_PAGES = 20
MAX_LIST_ITEMS = 2000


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
                    return None
                if response.status_code == 429:
                    raise PterodactylError("The Panel is rate-limiting customer identity checks.")
                if response.status_code < 200 or response.status_code >= 300:
                    raise PterodactylError("The Panel administrator account lookup failed.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > 64 * 1024:
                        raise PterodactylError("The Panel administrator account response was too large.")
                    body.extend(chunk)
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Game Panel.") from None
    try:
        payload = httpx.Response(200, content=bytes(body)).json()
        attributes = payload.get("attributes") if isinstance(payload, dict) else None
    except ValueError:
        raise PterodactylError("The Panel returned invalid customer identity data.") from None
    if not isinstance(attributes, dict):
        raise PterodactylError("The Panel returned an invalid customer identity.")
    returned_id = attributes.get("id")
    username = attributes.get("username")
    if (
        isinstance(returned_id, bool)
        or str(returned_id) != account_id
        or not isinstance(username, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,31}", username.strip())
    ):
        raise PterodactylError("The Panel returned an invalid customer identity.")
    return {"id": account_id, "username": username.strip().lower()}


async def verify_application_user_identity(account_id: str, username: str) -> bool:
    """Cross-check a customer-authenticated identity using the operator Application API key."""
    expected_username = username.strip().lower() if isinstance(username, str) else ""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,31}", expected_username):
        return False
    identity = await get_application_user_identity(str(account_id))
    return identity is not None and identity["username"] == expected_username



async def list_application_user_server_identifiers(account_id: str) -> list[str]:
    """Return exact server identifiers currently owned by one verified Panel account."""
    if not isinstance(account_id, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", account_id):
        return []
    if await get_application_user_identity(account_id) is None:
        return []
    token = get_operator_secret("pterodactyl_application_api_key")
    if not isinstance(token, str) or not token.startswith("ptla_") or len(token) > 512:
        raise ApplicationAPIConfigurationError("The administrator Application API key is unavailable.")
    origin = configured_operator_panel_origin()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "Application/vnd.pterodactyl.v1+json",
        "Content-Type": "application/json",
    }
    identifiers: set[str] = set()
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=4.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            for page in range(1, MAX_LIST_PAGES + 1):
                path = f"/api/application/servers?filter[owner_id]={account_id}&per_page=100&page={page}"
                async with client.stream("GET", origin + path, headers=headers) as response:
                    if response.is_redirect:
                        raise PterodactylError("The Panel redirected the administrator server inventory request.")
                    if response.status_code in {401, 403}:
                        raise ApplicationAPIConfigurationError(
                            "The administrator Application API key was rejected or lacks server-read permission."
                        )
                    if response.status_code == 429:
                        raise PterodactylError("The Panel is rate-limiting customer server inventory reads.")
                    if response.status_code < 200 or response.status_code >= 300:
                        raise PterodactylError("The Panel customer server inventory request failed.")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise PterodactylError("The Panel server inventory response was too large.")
                        body.extend(chunk)
                try:
                    payload = httpx.Response(200, content=bytes(body)).json()
                except ValueError:
                    raise PterodactylError("The Panel returned invalid customer server inventory JSON.") from None
                records, total_pages = _safe_panel_list_attributes(payload, label="customer server")
                for record in records:
                    owner_id = record.get("owner_id")
                    identifier = record.get("identifier")
                    if str(owner_id) != account_id:
                        continue
                    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", identifier):
                        raise PterodactylError("The Panel returned an invalid customer server identifier.")
                    identifiers.add(identifier)
                    if len(identifiers) > MAX_LIST_ITEMS:
                        raise PterodactylError("The customer account has more servers than Orinoco can safely authorise.")
                if page >= total_pages:
                    return sorted(identifiers)
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Game Panel.") from None
    raise PterodactylError("The Panel customer server inventory exceeded the safe pagination limit.")


def _safe_panel_list_attributes(payload: object, *, label: str) -> tuple[list[dict[str, object]], int]:
    """Validate one bounded paginated Application API list response."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise PterodactylError(f"The Panel returned an invalid {label} list.")
    data = payload["data"]
    if len(data) > 100:
        raise PterodactylError(f"The Panel returned too many {label} records.")
    meta = payload.get("meta")
    pagination = meta.get("pagination") if isinstance(meta, dict) else None
    if not isinstance(pagination, dict) and len(data) == 100:
        raise PterodactylError(f"The Panel omitted pagination details for a full {label} page.")
    total_pages = pagination.get("total_pages", 1) if isinstance(pagination, dict) else 1
    if isinstance(total_pages, bool) or not isinstance(total_pages, int) or not 1 <= total_pages <= MAX_LIST_PAGES:
        raise PterodactylError(f"The Panel returned invalid {label} pagination.")
    records = []
    for item in data:
        attributes = item.get("attributes") if isinstance(item, dict) else None
        if isinstance(attributes, dict):
            records.append(attributes)
    return records, total_pages


async def _application_get_json(client: httpx.AsyncClient, origin: str, headers: dict[str, str], path: str) -> dict:
    """Fetch one fixed, read-only Panel 1.x Application API list path."""
    if not re.fullmatch(r"/api/application/nests(?:\?per_page=100(?:&page=[1-9][0-9]?)?)?|/api/application/nests/[1-9][0-9]{0,9}/eggs\?per_page=100(?:&page=[1-9][0-9]?)?", path):
        raise PterodactylError("That Panel catalogue operation is not available.")
    try:
        async with client.stream("GET", origin + path, headers=headers) as response:
            if response.is_redirect:
                raise PterodactylError("The Panel redirected the administrator API request.")
            if response.status_code in {401, 403}:
                raise ApplicationAPIConfigurationError(
                    "The administrator Application API key was rejected or lacks Egg/Nest read permission."
                )
            if response.status_code == 404:
                raise PterodactylError(
                    "The configured Panel does not expose the Pterodactyl 1.x Nest/Egg endpoints."
                )
            if response.status_code == 429:
                raise PterodactylError("The Panel is rate-limiting Egg catalogue reads. Please retry shortly.")
            if response.status_code < 200 or response.status_code >= 300:
                raise PterodactylError("The Panel administrator Egg catalogue request failed.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise PterodactylError("The Panel Egg catalogue response was too large.")
                body.extend(chunk)
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Pterodactyl Panel.") from None
    try:
        result = httpx.Response(200, content=bytes(body)).json()
    except ValueError:
        raise PterodactylError("The Panel returned invalid Egg catalogue JSON.") from None
    if not isinstance(result, dict):
        raise PterodactylError("The Panel returned an invalid Egg catalogue response.")
    return result


async def list_installed_eggs() -> dict[str, object]:
    """Read the installed Panel 1.x Nests/Eggs without exposing scripts or variables."""
    try:
        token = get_operator_secret("pterodactyl_application_api_key")
    except RuntimeError:
        raise ApplicationAPIConfigurationError(
            "The administrator Application API key cannot be decrypted."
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
    nests: list[dict[str, object]] = []
    eggs: list[dict[str, object]] = []
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=4.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            first = await _application_get_json(client, origin, headers, "/api/application/nests?per_page=100")
            first_items, pages = _safe_panel_list_attributes(first, label="Nest")
            nests.extend(first_items)
            for page in range(2, pages + 1):
                payload = await _application_get_json(client, origin, headers, f"/api/application/nests?per_page=100&page={page}")
                records, _ = _safe_panel_list_attributes(payload, label="Nest")
                nests.extend(records)
            if len(nests) > MAX_LIST_ITEMS:
                raise PterodactylError("The Panel has more Nests than Orinoco can safely compare.")
            for nest in nests:
                nest_id = nest.get("id")
                if isinstance(nest_id, bool) or not isinstance(nest_id, int) or nest_id < 1:
                    continue
                nest_name = nest.get("name")
                safe_nest_name = nest_name[:120] if isinstance(nest_name, str) else "Unnamed Nest"
                path = f"/api/application/nests/{nest_id}/eggs?per_page=100"
                first_eggs = await _application_get_json(client, origin, headers, path)
                records, egg_pages = _safe_panel_list_attributes(first_eggs, label="Egg")
                for page_records in [records]:
                    for attributes in page_records:
                        egg_id = attributes.get("id")
                        egg_name = attributes.get("name")
                        if isinstance(egg_id, bool) or not isinstance(egg_id, int) or egg_id < 1 or not isinstance(egg_name, str):
                            continue
                        eggs.append({
                            "id": egg_id,
                            "name": egg_name[:200],
                            "nest_id": nest_id,
                            "nest_name": safe_nest_name,
                            "uuid": str(attributes.get("uuid", ""))[:64],
                            "author": str(attributes.get("author", ""))[:200],
                            "updated_at": str(attributes.get("updated_at", ""))[:80],
                        })
                for page in range(2, egg_pages + 1):
                    payload = await _application_get_json(
                        client, origin, headers,
                        f"/api/application/nests/{nest_id}/eggs?per_page=100&page={page}",
                    )
                    page_records, _ = _safe_panel_list_attributes(payload, label="Egg")
                    for attributes in page_records:
                        egg_id = attributes.get("id")
                        egg_name = attributes.get("name")
                        if isinstance(egg_id, bool) or not isinstance(egg_id, int) or egg_id < 1 or not isinstance(egg_name, str):
                            continue
                        eggs.append({
                            "id": egg_id,
                            "name": egg_name[:200],
                            "nest_id": nest_id,
                            "nest_name": safe_nest_name,
                            "uuid": str(attributes.get("uuid", ""))[:64],
                            "author": str(attributes.get("author", ""))[:200],
                            "updated_at": str(attributes.get("updated_at", ""))[:80],
                        })
                if len(eggs) > MAX_LIST_ITEMS:
                    raise PterodactylError("The Panel has more Eggs than Orinoco can safely compare.")
    except (httpx.HTTPError, OSError):
        raise PterodactylError("Orinoco could not reach the configured Pterodactyl Panel.") from None
    return {"panel_version_family": "1.x", "nest_count": len(nests), "egg_count": len(eggs), "eggs": eggs}
