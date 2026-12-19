"""Publisher for customer-opted-in Discord server status messages."""
from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import time
from datetime import UTC, datetime, timedelta

import discord

from orinoco.db import (
    complete_discord_server_status_check,
    disable_discord_server_status_subscription,
    discord_server_status_lease_is_current,
    get_database_path,
    get_discord_panel_account,
    get_discord_panel_customer_user_id,
    update_hosting_monitoring_provider_state,
)
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    PterodactylAuthenticationError,
    PterodactylRateLimitError,
    configured_panel_origin,
    get_server_resources,
    list_accessible_servers,
)

from orinoco.discord.status_scheduler import compute_status_poll_decision
from orinoco.heartbeats import read_heartbeat
from orinoco.resources import detect_resources

logger = logging.getLogger("orinoco.discord.status_posts")


def sanitize_status_server_name(server_name: object) -> str:
    """Bound a server-controlled name and remove line/control injection."""
    raw_name = re.sub(
        r"[\x00-\x1f\x7f]+", " ", str(server_name or "Game server")
    ).strip()[:100]
    return raw_name or "Game server"


async def _lease_is_current(subscription_id: int, token: str) -> bool:
    return await asyncio.to_thread(
        discord_server_status_lease_is_current,
        subscription_id=subscription_id,
        lease_token=token,
        database_path=get_database_path(),
    )


async def _linked_account_is_unchanged(
    discord_user_id: str,
    user_id: int,
    panel_account_id: str,
    expected_account: dict[str, object],
) -> bool:
    """Re-read the Discord link and credential record after provider network calls."""
    current_user_id = await asyncio.to_thread(
        get_discord_panel_customer_user_id,
        discord_user_id,
        database_path=get_database_path(),
    )
    current_account = await asyncio.to_thread(
        get_discord_panel_account,
        discord_user_id,
        panel_account_id,
        database_path=get_database_path(),
    )
    return bool(
        current_user_id == user_id
        and current_account is not None
        and current_account.get("panel_account_id") == panel_account_id
        and current_account.get("panel_origin") == expected_account.get("panel_origin")
        and current_account.get("encrypted_token") == expected_account.get("encrypted_token")
        and current_account.get("linked_at") == expected_account.get("linked_at")
    )


async def _record_shared_panel_provider_state(**kwargs: object) -> None:
    """Feed status-post provider observations into the shared Panel health/backoff state."""
    try:
        await asyncio.to_thread(
            update_hosting_monitoring_provider_state,
            **kwargs,
            database_path=get_database_path(),
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.info(
            "Shared Game Panel provider state update unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_provider_state_unavailable"},
        )


async def _customer_is_guild_member(
    client: discord.Client, guild_id: str, discord_user_id: str
) -> bool | None:
    """Return false only for confirmed absence; permission failures are inconclusive."""
    try:
        guild = client.get_guild(int(guild_id))
        if guild is None:
            guild = await client.fetch_guild(int(guild_id))
        await guild.fetch_member(int(discord_user_id))
    except discord.NotFound:
        return False
    except discord.Forbidden:
        # Missing member intent or a temporary Discord permission change must
        # not be misread as proof that the customer left the guild.
        return None
    return True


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




def _scheduler_metrics() -> dict[str, int | float]:
    """Read bounded cgroup and Discord queue pressure inputs for status cadence."""
    cpu_ratio = 0.0
    memory_ratio = 0.0
    try:
        profile = detect_resources()
        try:
            load = max(0.0, float(os.getloadavg()[0]))
            cpu_ratio = min(1.0, load / max(1, profile.cpu_count))
        except (AttributeError, NotImplementedError, OSError, TypeError, ValueError):
            cpu_ratio = 0.0
        if (
            profile.memory_limit_bytes
            and profile.memory_current_bytes is not None
            and profile.memory_limit_bytes > 0
        ):
            memory_ratio = min(
                1.0,
                max(0.0, profile.memory_current_bytes / profile.memory_limit_bytes),
            )
    except (OSError, RuntimeError, TypeError, ValueError):
        pass

    try:
        queue = read_heartbeat("discord_queue")
    except (OSError, ValueError, TypeError):
        queue = {}
    queue_depth = 0
    oldest_wait = 0
    processing_seconds = 0
    observed_at = queue.get("observed_at")
    try:
        observed = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
        age = (datetime.now(UTC) - observed.astimezone(UTC)).total_seconds()
        if 0 <= age <= 90:
            depth = queue.get("queue_depth", 0)
            wait = queue.get("oldest_wait_seconds", 0)
            processing = queue.get("processing_seconds", 0)
            if isinstance(depth, int) and not isinstance(depth, bool) and depth >= 0:
                queue_depth = depth
            if isinstance(wait, (int, float)) and not isinstance(wait, bool) and math.isfinite(wait) and wait >= 0:
                oldest_wait = int(wait)
            if isinstance(processing, (int, float)) and not isinstance(processing, bool) and math.isfinite(processing) and processing >= 0:
                processing_seconds = int(processing)
    except (TypeError, ValueError):
        pass
    return {
        "cpu_pressure_ratio": cpu_ratio,
        "memory_pressure_ratio": memory_ratio,
        "support_queue_depth": queue_depth,
        "support_queue_oldest_seconds": oldest_wait,
        "support_processing_seconds": processing_seconds,
    }


def should_defer_status_work() -> bool:
    """Defer non-essential status refreshes during critical host or support pressure."""
    metrics = _scheduler_metrics()
    return bool(
        metrics["cpu_pressure_ratio"] >= 0.95
        or metrics["memory_pressure_ratio"] >= 0.95
        or metrics["support_queue_depth"] >= 8
        or metrics["support_queue_oldest_seconds"] >= 300
        or metrics["support_processing_seconds"] >= 300
    )


async def _notify_customer(client: discord.Client, discord_user_id: str, reason: str) -> None:
    """Send a short private notice when a status post is automatically stopped."""
    try:
        user = client.get_user(int(discord_user_id))
        if user is None:
            user = await client.fetch_user(int(discord_user_id))
        await user.send(
            "Orinoco has paused one of your Cymru Hosting server status posts. "
            + reason
            + " If you still want it, check the channel and Game Panel link, then run /status_post again.",
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.info(
            "Discord status-post private notice unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_notice_unavailable"},
        )


async def _disable_and_notify(
    client: discord.Client,
    *,
    subscription_id: int,
    discord_user_id: str,
    guild_id: str,
    reason: str,
    lease_token: str,
    channel_id: str | None = None,
    message_id: str | None = None,
    server_name: str = "Game server",
) -> None:
    # Atomically revoke only the worker lease that observed the access loss.
    # A customer may have opted out and re-enabled the same record meanwhile.
    changed = await asyncio.to_thread(
        disable_discord_server_status_subscription,
        subscription_id=subscription_id,
        discord_user_id=discord_user_id,
        guild_id=guild_id,
        expected_lease_token=lease_token,
        database_path=get_database_path(),
    )
    if not changed:
        return

    # The lease is now revoked; edit only the already-stored message to make
    # the last observation visibly stale. Never create a replacement message.
    if channel_id and message_id:
        try:
            clean_name = discord.utils.escape_mentions(
                discord.utils.escape_markdown(server_name[:100])
            )
            await _edit_existing_message(
                client,
                guild_id,
                channel_id,
                message_id,
                "**Cymru Hosting server status**\n"
                + clean_name
                + "\nTracking stopped: " + reason
                + " The last confirmed status may now be stale and will not be refreshed.",
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.info(
                "Stopped Discord status post could not be marked (%s).",
                type(exc).__name__,
                extra={"event_code": "discord.status_post_stop_notice_unavailable"},
            )
    await _notify_customer(client, discord_user_id, reason)


def format_status_post_message(
    server_name: str,
    *,
    success: bool,
    state: str,
    last_success_state: str,
    last_success_at: str | None,
    unavailable_reason: str,
    now: datetime,
) -> str:
    """Render the confirmed Game Panel process state without claiming protocol reachability."""
    raw_name = sanitize_status_server_name(server_name)
    name = discord.utils.escape_mentions(discord.utils.escape_markdown(raw_name))
    if success:
        if state not in {"online", "offline"}:
            raise ValueError("A successful Panel check must be running or stopped.")
        label = "Running 🟢" if state == "online" else "Stopped 🔴"
        return (
            "**Cymru Hosting server status**\n" + name
            + "\n**Game Panel process:** " + label
            + "\nLast confirmed Panel check: <t:" + str(int(now.timestamp())) + ":R>"
            + "\nThis reports the Game Panel process state, not external game connectivity."
            + "\nThis message updates automatically. Use /status_post_off to stop it."
        )

    if last_success_state in {"online", "offline"} and isinstance(last_success_at, str):
        try:
            parsed = datetime.fromisoformat(last_success_at.replace("Z", "+00:00"))
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError("timestamp has no timezone")
            stale_label = "Running (stale)" if last_success_state == "online" else "Stopped (stale)"
            last_success_line = (
                "\nLast confirmed Panel process state: " + stale_label
                + "\nLast confirmed Panel check: <t:" + str(int(parsed.timestamp())) + ":R>"
            )
        except ValueError:
            last_success_line = "\nLast confirmed Panel check: unavailable"
    else:
        last_success_line = "\nLast confirmed Panel check: not yet available"
    return (
        "**Cymru Hosting server status**\n" + name
        + "\n**Current Panel check:** Temporarily unavailable ⚪"
        + last_success_line
        + "\n" + unavailable_reason
        + " This is not being treated as a stopped result."
        + "\nThis reports the Game Panel process state, not external game connectivity."
        + "\nThis message updates automatically. Use /status_post_off to stop it."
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

    try:
        customer_is_member = await _customer_is_guild_member(
            client, guild_id, discord_user_id
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.info(
            "Discord status-post guild membership check unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_membership_check_unavailable"},
        )
        return
    if customer_is_member is None:
        logger.info(
            "Discord status-post membership could not be verified; keeping the subscription paused for this cycle.",
            extra={"event_code": "discord.status_post_membership_inconclusive"},
        )
        return
    if not customer_is_member:
        await _disable_and_notify(
            client,
            subscription_id=subscription_id,
            discord_user_id=discord_user_id,
            guild_id=guild_id,
            lease_token=lease_token,
            channel_id=channel_id,
            message_id=message_id,
            server_name=str(subscription.get("server_name") or "Game server"),
            reason="You are no longer a member of the Discord guild where this status post was created.",
        )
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
        await _disable_and_notify(
            client,
            subscription_id=subscription_id,
            discord_user_id=discord_user_id,
            guild_id=guild_id,
            lease_token=lease_token,
            channel_id=channel_id,
            message_id=message_id,
            server_name=str(subscription.get("server_name") or "Game server"),
            reason="Your linked customer or Game Panel account is no longer available.",
        )
        return

    state = "inconclusive"
    success = False
    latency_ms = None
    provider_retry_after_seconds = 0
    discord_retry_after_seconds = 0
    unavailable_reason = "Orinoco couldn't verify the current server status."
    try:
        current_origin = configured_panel_origin()
        if current_origin != str(account["panel_origin"]):
            await _disable_and_notify(
                client,
                subscription_id=subscription_id,
                discord_user_id=discord_user_id,
                guild_id=guild_id,
                lease_token=lease_token,
                channel_id=channel_id,
                message_id=message_id,
                server_name=str(subscription.get("server_name") or "Game server"),
                reason="The configured Game Panel address changed. Please check your account link.",
            )
            return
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
            await _disable_and_notify(
                client,
                subscription_id=subscription_id,
                discord_user_id=discord_user_id,
                guild_id=guild_id,
                lease_token=lease_token,
                channel_id=channel_id,
                message_id=message_id,
                server_name=str(subscription.get("server_name") or "Game server"),
                reason="That server is no longer visible to your linked Game Panel account.",
            )
            return

        if not await _linked_account_is_unchanged(
            discord_user_id, user_id, panel_account_id, account
        ):
            await _disable_and_notify(
                client,
                subscription_id=subscription_id,
                discord_user_id=discord_user_id,
                guild_id=guild_id,
                lease_token=lease_token,
                channel_id=channel_id,
                message_id=message_id,
                server_name=str(subscription.get("server_name") or "Game server"),
                reason="Your linked customer or Game Panel account changed during the status check.",
            )
            return
        if not await _lease_is_current(subscription_id, lease_token):
            return
        started = time.monotonic()
        resources = await get_server_resources(current_origin, token, server_identifier)
        latency_ms = min(3_600_000, max(0, int((time.monotonic() - started) * 1000)))
        await _record_shared_panel_provider_state(
            latency_ms=latency_ms,
            failed=False,
        )
        raw_state = resources.get("current_state")
        if raw_state == "running":
            state, success = "online", True
        elif raw_state == "offline":
            state, success = "offline", True
        else:
            unavailable_reason = "The Game Panel did not provide a confirmed online/offline state."
    except asyncio.CancelledError:
        raise
    except PterodactylAuthenticationError as exc:
        logger.info(
            "Discord status-post Panel authentication unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_panel_auth_failed"},
        )
        await _disable_and_notify(
            client,
            subscription_id=subscription_id,
            discord_user_id=discord_user_id,
            guild_id=guild_id,
            lease_token=lease_token,
            channel_id=channel_id,
            message_id=message_id,
            server_name=str(subscription.get("server_name") or "Game server"),
            reason="The linked Game Panel key no longer has access. Please relink your account.",
        )
        return
    except PterodactylRateLimitError as exc:
        provider_retry_after_seconds = max(1, min(3600, int(exc.retry_after_seconds or 60)))
        await _record_shared_panel_provider_state(
            retry_after_until=datetime.now(UTC) + timedelta(seconds=provider_retry_after_seconds),
            failed=True,
        )
        unavailable_reason = "The Game Panel is rate-limiting status checks."
    except Exception as exc:
        await _record_shared_panel_provider_state(failed=True)
        logger.info(
            "Discord status-post provider check unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_provider_unavailable"},
        )

    if not await _lease_is_current(subscription_id, lease_token):
        return

    now = datetime.now(UTC)
    body = format_status_post_message(
        str(subscription.get("server_name") or "Game server"),
        success=success,
        state=state,
        last_success_state=(
            state if success else str(subscription.get("last_success_state") or "unknown")
        ),
        last_success_at=(
            now.isoformat() if success else (
                str(subscription["last_success_at"])
                if subscription.get("last_success_at") is not None else None
            )
        ),
        unavailable_reason=unavailable_reason,
        now=now,
    )
    if not await _linked_account_is_unchanged(
        discord_user_id, user_id, panel_account_id, account
    ):
        await _disable_and_notify(
            client,
            subscription_id=subscription_id,
            discord_user_id=discord_user_id,
            guild_id=guild_id,
            lease_token=lease_token,
            channel_id=channel_id,
            message_id=message_id,
            server_name=str(subscription.get("server_name") or "Game server"),
            reason="Your linked customer or Game Panel account changed before the status update.",
        )
        return
    if not await _lease_is_current(subscription_id, lease_token):
        return
    try:
        await _edit_existing_message(client, guild_id, channel_id, message_id, body)
    except asyncio.CancelledError:
        raise
    except (discord.NotFound, discord.Forbidden, RuntimeError) as exc:
        logger.info(
            "Discord status-post target is unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_target_unavailable"},
        )
        await _disable_and_notify(
            client,
            subscription_id=subscription_id,
            discord_user_id=discord_user_id,
            guild_id=guild_id,
            lease_token=lease_token,
            reason="The status channel or message was deleted, or Orinoco lost permission to edit it.",
        )
        return
    except discord.HTTPException as exc:
        logger.info(
            "Discord status-post edit deferred (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.status_post_edit_unavailable"},
        )
        success = False
        state = "inconclusive"
        latency_ms = None
        if exc.status == 429:
            discord_retry_after_seconds = max(1, min(3600, int(getattr(exc, "retry_after", 60) or 60)))

    metrics = _scheduler_metrics()
    failures = int(subscription.get("failure_count") or 0)
    stable = int(subscription.get("stable_successes") or 0)
    decision = compute_status_poll_decision(
        current_interval_seconds=int(subscription.get("effective_interval_seconds") or 300),
        cpu_pressure_ratio=float(metrics["cpu_pressure_ratio"]),
        memory_pressure_ratio=float(metrics["memory_pressure_ratio"]),
        support_queue_depth=int(metrics["support_queue_depth"]),
        support_queue_oldest_seconds=int(metrics["support_queue_oldest_seconds"]),
        support_processing_seconds=int(metrics["support_processing_seconds"]),
        discord_retry_after_seconds=discord_retry_after_seconds,
        provider_retry_after_seconds=provider_retry_after_seconds,
        provider_latency_ms=int(latency_ms or subscription.get("last_latency_ms") or 0),
        provider_consecutive_failures=0 if success else failures + 1,
        stable_successes=stable + 1 if success else 0,
    )
    logger.info(
        "Discord status-post cadence adjusted (%s).",
        decision.reason,
        extra={
            "event_code": "discord.status_post_cadence",
            "reason": decision.reason,
            "interval_seconds": decision.interval_seconds,
        },
    )

    await asyncio.to_thread(
        complete_discord_server_status_check,
        subscription_id=subscription_id,
        lease_token=lease_token,
        state=state,
        success=success,
        effective_interval_seconds=decision.interval_seconds,
        latency_ms=latency_ms,
        now=now,
        database_path=get_database_path(),
    )
