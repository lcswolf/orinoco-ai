"""Optional Discord account linking and administrator channel policy APIs."""

from __future__ import annotations

import hashlib
import hmac
import os

from orinoco.runtime_settings import get_runtime_setting
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from orinoco.auth.sessions import get_session_user
from orinoco.db import (
    DiscordLinkError,
    create_discord_link_code,
    delete_discord_channel_policy,
    get_database_path,
    get_discord_channel_policy,
    is_discord_account_linked,
    list_discord_channel_policies,
    set_discord_channel_policy,
    unlink_discord_account,
)

router = APIRouter(prefix="/api/discord", tags=["discord"])
LINK_CODE_LIFETIME_SECONDS = 600


def discord_integration_enabled() -> bool:
    """The text module is available only when explicitly enabled with a token."""
    enabled = bool(get_runtime_setting("modules.discord"))
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    return enabled and bool(token)


def _require_csrf(request: Request) -> None:
    """Require a valid browser session CSRF token for account mutations."""
    expected = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token")
    if (
        not isinstance(expected, str)
        or not isinstance(supplied, str)
        or not hmac.compare_digest(expected, supplied)
    ):
        raise HTTPException(status_code=403, detail="Refresh the page and try again.")


def _require_admin(request: Request):
    return get_session_user(request, require_admin=True)


class DiscordChannelPolicyRequest(BaseModel):
    """Administrator-controlled guild/channel allowlist entry."""

    guild_id: str = Field(min_length=1, max_length=20)
    channel_id: str = Field(min_length=1, max_length=20)
    enabled: bool
    mode: Literal["mention_only", "natural"]

    @field_validator("guild_id", "channel_id")
    @classmethod
    def ids_must_be_snowflakes(cls, value: str) -> str:
        if not value.isascii() or not value.isdecimal() or value.startswith("0") or len(value) > 20 or int(value) > 18446744073709551615:
            raise ValueError("Discord IDs must be decimal snowflake strings.")
        return value


@router.get("/status")
async def discord_status(request: Request) -> dict[str, bool]:
    """Return only whether the module is enabled and the current account is linked."""
    user = get_session_user(request)
    return {
        "enabled": discord_integration_enabled(),
        "linked": is_discord_account_linked(user.id, database_path=get_database_path()),
    }


@router.post("/link-code")
async def issue_discord_link_code(request: Request) -> dict[str, object]:
    """Issue a one-time code to a signed-in user; only its hash is persisted."""
    _require_csrf(request)
    user = get_session_user(request)
    if not discord_integration_enabled():
        raise HTTPException(status_code=503, detail="Discord integration is not enabled.")
    database_path = get_database_path()
    if is_discord_account_linked(user.id, database_path=database_path):
        raise HTTPException(status_code=409, detail="This account is already linked to Discord.")

    code = secrets.token_urlsafe(24)
    code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
    expires_at = datetime.now(UTC) + timedelta(seconds=LINK_CODE_LIFETIME_SECONDS)
    try:
        create_discord_link_code(
            user.id,
            code_hash,
            expires_at.isoformat(),
            database_path=database_path,
        )
    except DiscordLinkError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "code": code,
        "expires_at": expires_at.isoformat(),
        "expires_in_seconds": LINK_CODE_LIFETIME_SECONDS,
    }


@router.post("/unlink")
async def unlink_discord(request: Request) -> dict[str, bool]:
    """Revoke the current account's Discord identity and outstanding codes."""
    _require_csrf(request)
    user = get_session_user(request)
    return {
        "unlinked": unlink_discord_account(
            user.id,
            database_path=get_database_path(),
        )
    }


@router.get("/admin/channels")
async def admin_list_discord_channels(request: Request) -> dict[str, object]:
    """List configured Discord channels to administrators only."""
    _require_admin(request)
    return {
        "channels": list_discord_channel_policies(database_path=get_database_path())
    }


@router.put("/admin/channels")
async def admin_set_discord_channel(
    payload: DiscordChannelPolicyRequest,
    request: Request,
) -> dict[str, object]:
    """Create or update a Discord channel policy after administrator/CSRF checks."""
    _require_csrf(request)
    admin = _require_admin(request)
    try:
        policy = set_discord_channel_policy(
            payload.guild_id,
            payload.channel_id,
            enabled=payload.enabled,
            mode=payload.mode,
            updated_by_user_id=admin.id,
            database_path=get_database_path(),
        )
    except DiscordLinkError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"channel": policy}


@router.delete("/admin/channels/{guild_id}/{channel_id}")
async def admin_delete_discord_channel(
    guild_id: str,
    channel_id: str,
    request: Request,
) -> dict[str, bool]:
    """Remove a configured channel, returning it to default-deny."""
    _require_csrf(request)
    _require_admin(request)
    try:
        deleted = delete_discord_channel_policy(
            guild_id,
            channel_id,
            database_path=get_database_path(),
        )
    except DiscordLinkError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"deleted": deleted}
