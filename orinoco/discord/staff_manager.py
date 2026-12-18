"""Separate, read-only Discord staff server discovery.

This command is intentionally not part of the customer-owned /server flow. It
revalidates active grants and live Game Panel account/server ownership each time.
No server mutation or customer credential is exposed here.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

import discord
from discord import app_commands

from orinoco.db import get_database_path, list_discord_staff_grants
from orinoco.discord.routes import discord_integration_enabled
from orinoco.discord.staff_access import StaffGrant, evaluate_staff_grant
from orinoco.hosting.application_api import (
    ApplicationAPIConfigurationError,
    get_application_user_identity,
    list_application_user_server_identifiers,
)
from orinoco.hosting.pterodactyl import PterodactylError
from orinoco.runtime_settings import get_runtime_setting

logger = logging.getLogger(__name__)


def _parse_expiry(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid staff grant expiry.")
    return datetime.fromisoformat(value)


async def build_staff_server_listing(discord_user_id: str) -> list[dict[str, object]]:
    """Return only currently owned servers covered by this Discord user's live grants."""
    grants = await asyncio.to_thread(
        list_discord_staff_grants,
        discord_user_id=discord_user_id,
        include_revoked=False,
        limit=500,
        database_path=get_database_path(),
    )
    grouped: dict[str, dict[str, object]] = {}
    for item in grants:
        tenant_id = str(item["tenant_id"])
        identity = await get_application_user_identity(tenant_id)
        if identity is None:
            continue
        current_ids = await list_application_user_server_identifiers(tenant_id)
        grant = StaffGrant(
            grant_id=str(item["grant_id"]),
            discord_user_id=str(item["discord_user_id"]),
            tenant_id=tenant_id,
            scope=str(item["scope"]),  # type: ignore[arg-type]
            resource_ids=frozenset(str(value) for value in item["resource_ids"]),
            capabilities=frozenset(str(value) for value in item["capabilities"]),
            granted_by=str(item["granted_by_admin_user_id"]),
            expires_at=_parse_expiry(item["expires_at"]),
            revoked_at=None,
        )
        allowed: set[str] = set()
        for server_id in current_ids:
            for capability in grant.capabilities:
                decision = evaluate_staff_grant(
                    grant,
                    discord_user_id=discord_user_id,
                    tenant_id=tenant_id,
                    resource_id=server_id,
                    capability=capability,
                )
                if decision.allowed:
                    allowed.add(server_id)
                    break
        if allowed:
            entry = grouped.setdefault(
                tenant_id,
                {"tenant_id": tenant_id, "username": identity["username"], "servers": set(), "capabilities": set()},
            )
            entry["servers"].update(allowed)  # type: ignore[union-attr]
            entry["capabilities"].update(grant.capabilities)  # type: ignore[union-attr]
    return [
        {
            "tenant_id": tenant_id,
            "username": str(item["username"]),
            "servers": sorted(item["servers"]),  # type: ignore[arg-type]
            "capabilities": sorted(item["capabilities"]),  # type: ignore[arg-type]
        }
        for tenant_id, item in sorted(grouped.items())
    ]


def register_staff_manager(client: discord.Client) -> None:
    """Register a separate ephemeral staff command; customer /server remains unchanged."""
    @client.tree.command(name="staff_servers", description="Show servers currently assigned to your Orinoco staff access")
    async def staff_servers(interaction: discord.Interaction) -> None:
        private_response = interaction.guild is not None
        if not discord_integration_enabled() or not bool(get_runtime_setting("modules.hosting_support")):
            await interaction.response.send_message(
                "Game Panel staff access is currently disabled by the administrator.",
                ephemeral=private_response,
            )
            return
        await interaction.response.defer(ephemeral=private_response, thinking=True)
        try:
            groups = await build_staff_server_listing(str(interaction.user.id))
        except (ApplicationAPIConfigurationError, PterodactylError):
            await interaction.followup.send(
                "I couldn't verify your current staff access against the Game Panel. No server access was provided; please try again later.",
                ephemeral=private_response,
            )
            return
        except Exception as exc:
            logger.warning("Discord staff server discovery failed (%s).", type(exc).__name__)
            await interaction.followup.send(
                "I couldn't safely load your staff server list. No server access was provided; please contact an administrator.",
                ephemeral=private_response,
            )
            return
        if not groups:
            await interaction.followup.send(
                "You don't currently have any active Orinoco staff server assignments.",
                ephemeral=private_response,
            )
            return
        lines = ["**Your current Orinoco staff server assignments**"]
        for group in groups:
            lines.append(f"**{group['username']}** (Game Panel account {group['tenant_id']})")
            lines.extend(f"• `{server_id}`" for server_id in group["servers"])
            lines.append("Capabilities: " + ", ".join(group["capabilities"]))
        message = "\n".join(lines)
        await interaction.followup.send(message[:1900], ephemeral=private_response)
    
    # Keep privileged staff discovery out of the public /help catalogue.
    staff_servers.extras["public_help"] = False
