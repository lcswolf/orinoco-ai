"""Publisher for customer-opted-in Discord server status messages."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime

import discord

from orinoco.db import (
    complete_discord_server_status_check,
    disable_discord_server_status_subscription,
    discord_server_status_lease_is_current,
    get_database_path,
    get_discord_panel_account,
    get_discord_panel_customer_user_id,
)
from orinoco.discord.status_scheduler import compute_status_poll_decision
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    PterodactylError,
    configured_panel_origin,
    get_server_resources,
    list_accessible_servers,
)

logger = logging.getLogger("orinoco.discord.status_posts")


async def _lease_is_current(subscription_id: int, token: str) -> bool:
    return await asyncio.to_thread(
        discord_server_status_lease_is_current,
        subscription_id=subscription_id,
        lease_token=token,
        database_path=get_database_path(),
    )


async def _edit_existing_message(
    client: discord.Client,
    guild_id: str,
    channel_id: str,
    message_id: str,
    content: str,
) -> None:
    channel = client.get_channel(int(channel_id))
    if channel is None:
        channel = await client.fetch_channel(int(channel_id))
    if not isinstance(channel, discord.TextChannel):
        raise RuntimeError("The original status channel is unavailable.")
    if channel.guild.id != int(guild_id):
        raise RuntimeError("The original status guild no longer matches.")
    message = await channel.fetch_message(int(message_id))
    await message.edit(
        content=content[:1800],
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def refresh_status_message(
    client: discord.Client,
    subscription: dict[str, object],
) -> None:
    """Revalidate ownership and server inventory before editing one stored message."""
    subscription_id = int(subscription["subscription_id"])
    lease_token = str(subscription["lease_token"])
    discord_user_id = str(subscription["discord_user_id"])
    guild_id = str(subscription["guild_id"])
    channel_id = str(subscription["channel_id"])
    message_id = str(subscription["message_id"])
    user_id = int(subscription["user_id"])
    panel_account_id = str(subscription["panel_account_id"])
    server_identifier = str(subscription["server_identifier"])

    if not await _lease_is_current(subscription_id, lease_token):
        return

    linked_user_id = await asyncio.to_thread(
        get_discord_panel_customer_user_id,
        discord_user_id,
        database_path=get_database_path(),
    )
    account = await asyncio.to_thread(
        get_discord_panel_account,
        discord_user_id,
        panel_account_id,
        database_path=get_database_path(),
    )
    if linked_user_id != user_id or account is None:
        await asyncio.to_thread(
            disable_discord_server_status_subscription,
            subscription_id=subscription_id,
            discord_user_id=discord_user_id,
            guild_id=guild_id,
            database_path=get_database_path(),
        )
        return

    state = "inconclusive"
    success = False
    latency_ms = None
    unavailable_reason = "Orinoco couldn't verify the current server status."
    try:
        current_origin = configured_panel_origin()
        if current_origin != str(account["panel_origin"]):
            raise PterodactylError("The configured Game Panel URL changed.")
        token = decrypt_client_token(str(account["encrypted_token"]))
        inventory = await list_accessible_servers(current_origin, token)
        target = next(
            (
                item for item in inventory
                if isinstance(item, dict)
                and str(item.get("identifier", "")) == server_identifier
            ),
            None,
        )
        if target is None:
            if await _lease_is_current(subscription_id, lease_token):
                name = discord.utils.escape_markdown(
                    str(subscription.get("server_name") or "Game server")[:100]
                )
                try:
                    await _edit_existing_message(
                        client, guild_id, channel_id, message_id,
                        "**Cymru Hosting server status**\n" + name
                        + "\nTracking stopped: this server is no longer visible to your linked Game Panel account.",
                    )
                except (discord.NotFound, discord.Forbidden):
                    pass
            await asyncio.to_thread(
                disable_discord_server_status_subscription,
                subscription_id=subscription_id,
                discord_user_id=discord_user_id,
                guild_id=guild_id,
                database_path=get_database_path(),
            )
            return

        if not await _lease_is_current(subscription_id, lease_token):
            return
        started = time.monotonic()
        resources = await get_server_resources(current_origin, token, server_identifier)
        latency_ms = min(3_600_000, max(0, int((time.monotonic() - started) * 1000)))
        raw_state = resources.get("current_state")
        if raw_state == "running":
            state, success = "online", True
        elif raw_state == "offline":
            state, success = "offline", True
        else:
            unavailable_reason = "The Game Panel did not provide a confirmed online/offline state."
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.info(
            "Discord status-post provider check unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_provider_unavailable"},
        )

    if not await _lease_is_current(subscription_id, lease_token):
        return

    now = datetime.now(UTC)
    name = discord.utils.escape_markdown(
        str(subscription.get("server_name") or "Game server")[:100]
    )
    if success:
        label = "Online 🟢" if state == "online" else "Offline 🔴"
        body = (
            "**Cymru Hosting server status**\n" + name
            + "\n**Status:** " + label
            + "\nLast checked: <t:" + str(int(now.timestamp())) + ":R>"
            + "\nThis message updates automatically. Use /status_post_off to stop it."
        )
    else:
        body = (
            "**Cymru Hosting server status**\n" + name
            + "\n**Status:** Temporarily unavailable ⚪\n" + unavailable_reason
            + " This is not being treated as an offline result."
            + "\nLast checked: <t:" + str(int(now.timestamp())) + ":R>"
            + "\nThis message updates automatically. Use /status_post_off to stop it."
        )
    try:
        await _edit_existing_message(client, guild_id, channel_id, message_id, body)
    except asyncio.CancelledError:
        raise
    except (discord.NotFound, discord.Forbidden):
        await asyncio.to_thread(
            disable_discord_server_status_subscription,
            subscription_id=subscription_id,
            discord_user_id=discord_user_id,
            guild_id=guild_id,
            database_path=get_database_path(),
        )
        return
    except Exception as exc:
        logger.info(
            "Discord status-post message edit deferred (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_edit_unavailable"},
        )
        success = False
        state = "inconclusive"
        latency_ms = None

    failures = int(subscription.get("failure_count") or 0)
    stable = int(subscription.get("stable_successes") or 0)
    decision = compute_status_poll_decision(
        current_interval_seconds=int(subscription.get("effective_interval_seconds") or 300),
        provider_consecutive_failures=0 if success else failures + 1,
        stable_successes=stable + 1 if success else 0,
    )
    interval = decision.interval_seconds

    await asyncio.to_thread(
        complete_discord_server_status_check,
        subscription_id=subscription_id,
        lease_token=lease_token,
        state=state,
        success=success,
        effective_interval_seconds=interval,
        latency_ms=latency_ms,
        now=now,
        database_path=get_database_path(),
    )
