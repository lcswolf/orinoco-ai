"""Fail-closed bridge from a verified Panel account to its Discord owner."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

from orinoco.db import (
    DEFAULT_DATABASE_PATH,
    get_discord_panel_owner_credentials,
)
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    PterodactylError,
    configured_panel_origin,
    get_client_account,
    list_accessible_servers,
)

logger = logging.getLogger(__name__)


async def resolve_verified_discord_server_owner(
    panel_origin: str,
    verified_panel_account_id: str,
    server_identifier: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> str | None:
    """Resolve a Discord DM recipient only after fresh cross-surface verification.

    The caller must obtain verified_panel_account_id from a successful, fresh
    /api/client/account request made with the web/customer credential associated
    with the monitoring subscription. This function then finds the explicitly
    linked Discord credential for the exact same origin and numeric Panel ID,
    revalidates that credential against /api/client/account, and verifies the
    exact server is still marked as owned by that account.

    A missing, ambiguous, stale, mismatched, inactive, inaccessible or
    non-owner identity returns None. No usernames or Orinoco user IDs are used
    as identity evidence. The function sends no messages and grants no consent.
    """
    if (
        not isinstance(panel_origin, str)
        or len(panel_origin) > 512
        or panel_origin != panel_origin.strip().rstrip("/")
    ):
        return None
    parsed = urlsplit(panel_origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        return None
    try:
        if configured_panel_origin() != panel_origin:
            return None
    except Exception:
        return None
    if (
        not isinstance(verified_panel_account_id, str)
        or not re.fullmatch(r"[1-9][0-9]{0,19}", verified_panel_account_id)
        or not isinstance(server_identifier, str)
        or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier)
    ):
        return None

    try:
        candidates = await asyncio.to_thread(
            get_discord_panel_owner_credentials,
            panel_origin,
            verified_panel_account_id,
            database_path=database_path,
        )
        # Never choose between multiple recipients. Ambiguity is a hard stop.
        if len(candidates) != 1:
            return None
        candidate = candidates[0]
        discord_user_id = candidate.get("discord_user_id")
        encrypted_token = candidate.get("encrypted_token")
        if (
            not isinstance(discord_user_id, str)
            or not re.fullmatch(r"[0-9]{17,20}", discord_user_id)
            or not isinstance(encrypted_token, str)
            or not encrypted_token
        ):
            return None

        token = decrypt_client_token(encrypted_token)
        identity = await get_client_account(panel_origin, token)
        if identity.get("id") != verified_panel_account_id:
            return None

        servers = await list_accessible_servers(panel_origin, token)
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
