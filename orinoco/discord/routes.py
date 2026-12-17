"""Optional Discord account linking and administrator channel policy APIs."""

from __future__ import annotations

import hmac
from typing import Literal

from orinoco.discord.credentials import (
    discord_bot_token_configured,
    remove_discord_bot_token,
    save_discord_bot_token,
)
from orinoco.runtime_settings import get_runtime_setting

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, field_validator

from orinoco.auth.sessions import get_session_user
from orinoco.db import (
    DiscordLinkError,
    delete_discord_channel_policy,
    get_database_path,
    get_discord_channel_policy,
    list_discord_channel_policies,
    set_discord_channel_policy,
)

router = APIRouter(prefix="/api/discord", tags=["discord"])
def discord_integration_enabled() -> bool:
    """The text module is available only when explicitly enabled with a token."""
    enabled = bool(get_runtime_setting("modules.discord"))
    return enabled and discord_bot_token_configured()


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


class DiscordBotCredentialRequest(BaseModel):
    """Write-only operator Discord bot token payload."""

    bot_token: SecretStr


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
async def retired_discord_status(request: Request) -> dict[str, bool]:
    """Retire the old web-account link status; customer linking is Discord-native."""
    raise HTTPException(
        status_code=410,
        detail="Web-account Discord linking has been retired. Use a private Discord DM with Orinoco.",
    )


@router.post("/link-code")
async def retired_discord_link_code(request: Request) -> None:
    """Retire the old web-issued linking code endpoint."""
    raise HTTPException(
        status_code=410,
        detail="Customer linking now happens in a private Discord DM with /link.",
    )


@router.post("/unlink")
async def retired_discord_unlink(request: Request) -> None:
    """Retire the old web-account unlink endpoint."""
    raise HTTPException(
        status_code=410,
        detail="Manage Cymru Hosting Game Panel account links in a private Discord DM with /unlink.",
    )


@router.get("/admin/credential")
async def admin_discord_credential_status(request: Request) -> dict[str, bool]:
    """Expose token presence only; never return the stored secret."""
    _require_admin(request)
    return {"configured": discord_bot_token_configured()}


@router.put("/admin/credential")
async def admin_save_discord_credential(
    payload: DiscordBotCredentialRequest,
    request: Request,
) -> dict[str, bool]:
    """Encrypt and save the operator bot token after admin and CSRF checks."""
    _require_csrf(request)
    admin = _require_admin(request)
    token = payload.bot_token.get_secret_value()
    if not token.strip() or len(token) > 512:
        raise HTTPException(status_code=422, detail="Enter a valid Discord bot token.")
    try:
        save_discord_bot_token(token, updated_by_user_id=admin.id)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"configured": True, "restart_required": True}


@router.delete("/admin/credential")
async def admin_remove_discord_credential(request: Request) -> dict[str, bool]:
    """Remove the stored bot token; any legacy deployment fallback remains in place."""
    _require_csrf(request)
    _require_admin(request)
    removed = remove_discord_bot_token()
    return {"removed": removed, "configured": discord_bot_token_configured(), "restart_required": True}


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
