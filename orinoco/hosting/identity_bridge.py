"""Fail-closed bridge from an Orinoco customer account to its Discord owner."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

from orinoco.db import (
    DEFAULT_DATABASE_PATH,
    get_discord_panel_owner_credentials,
    get_hosting_client_credential,
)
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    configured_panel_origin,
    get_client_account,
    list_accessible_servers,
)

logger = logging.getLogger(__name__)


async def resolve_verified_discord_server_owner(
    customer_user_id: int,
    server_identifier: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> str | None:
    """Resolve a Discord DM recipient only after fresh two-credential verification.

    The customer credential is loaded from the supplied active Orinoco account
    and freshly verified against /api/client/account. Its returned numeric Panel
    account ID and exact configured HTTPS origin are then used to find the
    explicitly linked Discord credential. That credential is independently
    revalidated against /api/client/account, and the exact server is re-fetched
    to require is_server_owner=True.

    A missing, ambiguous, stale, mismatched, inactive, inaccessible or
    non-owner identity returns None. Usernames and Discord/Orinoco IDs are
    never treated as proof of Panel identity. This function sends no messages
    and grants no consent.
    """
    if (
        isinstance(customer_user_id, bool)
        or not isinstance(customer_user_id, int)
        or customer_user_id <= 0
        or not isinstance(server_identifier, str)
        or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier)
    ):
        return None

    try:
        configured_origin = configured_panel_origin()
        parsed = urlsplit(configured_origin)
        if (
            len(configured_origin) > 512
            or configured_origin != configured_origin.strip().rstrip("/")
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            return None

        customer_credential = await asyncio.to_thread(
            get_hosting_client_credential,
            customer_user_id,
            database_path=database_path,
        )
        if customer_credential is None:
            return None
        panel_origin = customer_credential.get("panel_origin")
        encrypted_customer_token = customer_credential.get("encrypted_token")
        if panel_origin != configured_origin or not isinstance(encrypted_customer_token, str):
            return None

        customer_token = decrypt_client_token(encrypted_customer_token)
        customer_identity = await get_client_account(panel_origin, customer_token)
        panel_account_id = customer_identity.get("id")
        if (
            not isinstance(panel_account_id, str)
            or not re.fullmatch(r"[1-9][0-9]{0,19}", panel_account_id)
        ):
            return None

        candidates = await asyncio.to_thread(
            get_discord_panel_owner_credentials,
            panel_origin,
            panel_account_id,
            database_path=database_path,
        )
        # Never choose between multiple recipients. Ambiguity is a hard stop.
        if len(candidates) != 1:
            return None
        candidate = candidates[0]
        discord_user_id = candidate.get("discord_user_id")
        encrypted_discord_token = candidate.get("encrypted_token")
        if (
            not isinstance(discord_user_id, str)
            or not re.fullmatch(r"[0-9]{17,20}", discord_user_id)
            or not isinstance(encrypted_discord_token, str)
            or not encrypted_discord_token
        ):
            return None

        discord_token = decrypt_client_token(encrypted_discord_token)
        discord_identity = await get_client_account(panel_origin, discord_token)
        if discord_identity.get("id") != panel_account_id:
            return None

        servers = await list_accessible_servers(panel_origin, discord_token)
        matching = [
            item for item in servers
            if isinstance(item, dict)
            and item.get("identifier") == server_identifier
        ]
        if len(matching) != 1 or matching[0].get("is_server_owner") is not True:
            return None
        return discord_user_id
    except Exception:
        # Provider, credential and persistence failures all fail closed. Avoid
        # logging exception text because provider errors can contain user data.
        logger.warning(
            "Verified Discord owner resolution failed closed.",
            extra={"event_code": "hosting.identity_bridge_verification_failed"},
        )
        return None
