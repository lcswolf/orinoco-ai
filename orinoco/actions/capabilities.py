"""Application-owned capability registry.

This registry is the source of truth for what Orinoco may claim it can do.
The language model may describe these capabilities but cannot add or enable them.
"""

from __future__ import annotations

from typing import Any

_CAPABILITIES: tuple[dict[str, Any], ...] = (
    {
        "id": "discord.general_support",
        "label": "General Discord support",
        "status": "implemented",
        "mode": "conversation",
        "scope": "public_help",
        "requires_linked_account": False,
        "confirmation_required": False,
        "description": "Answer general hosting and game-server questions in approved Discord guild channels and enabled DMs.",
        "limitations": [
            "Guild channels must be allowlisted by an administrator.",
            "Private DM support can be disabled in Orinoco's Discord settings.",
        ],
    },
    {
        "id": "hosting.server_inventory",
        "label": "Customer server inventory",
        "status": "implemented",
        "mode": "read_only",
        "scope": "linked_customer_servers",
        "requires_linked_account": True,
        "confirmation_required": False,
        "description": "List only servers visible to the customer's linked Pterodactyl Client API credential.",
        "limitations": ["Does not grant access to other customers' servers or panel-wide inventory."],
    },
    {
        "id": "hosting.server_resources",
        "label": "Customer server resource status",
        "status": "implemented",
        "mode": "read_only",
        "scope": "linked_customer_servers",
        "requires_linked_account": True,
        "confirmation_required": False,
        "description": "Read resource status for a server in the customer's freshly retrieved accessible-server list.",
        "limitations": ["Does not report host-wide node capacity.", "Does not change server state."],
    },
    {
        "id": "minecraft.public_status",
        "label": "Public Minecraft status check",
        "status": "implemented",
        "mode": "read_only",
        "scope": "explicit_public_endpoint",
        "requires_linked_account": False,
        "confirmation_required": False,
        "description": "Perform a bounded one-off Java or Bedrock status query for an explicitly supplied public endpoint.",
        "limitations": ["A status response is not a guarantee of gameplay health."],
    },
    {
        "id": "pterodactyl.server_power",
        "label": "Start, stop or restart customer servers",
        "status": "implemented",
        "mode": "confirmation_required",
        "scope": "linked_customer_servers",
        "requires_linked_account": True,
        "confirmation_required": True,
        "description": "Start, stop or restart a customer's own Pterodactyl server after an exact private-DM confirmation and fresh ownership and provider-permission checks.",
        "limitations": ["Administrator opt-in is off by default.", "Available only through private Discord DMs.", "Requires the linked customer's Client API key to grant the specific power permission.", "Does not allow file, configuration, plugin or panel administration."],
    },
    {
        "id": "pterodactyl.server_configuration",
        "label": "Change server configuration",
        "status": "unavailable",
        "mode": "disabled",
        "scope": "linked_customer_servers",
        "requires_linked_account": True,
        "confirmation_required": True,
        "description": "Changing startup settings, resource limits or other server configuration is not currently supported.",
        "limitations": ["No approved configuration mutation adapter is installed."],
    },
    {
        "id": "pterodactyl.files",
        "label": "Manage server files",
        "status": "unavailable",
        "mode": "disabled",
        "scope": "linked_customer_servers",
        "requires_linked_account": True,
        "confirmation_required": True,
        "description": "Read or modify customer server files is not currently supported.",
        "limitations": ["No file-management adapter is installed."],
    },
    {
        "id": "pterodactyl.plugins",
        "label": "Install or update game plugins",
        "status": "unavailable",
        "mode": "disabled",
        "scope": "linked_customer_servers",
        "requires_linked_account": True,
        "confirmation_required": True,
        "description": "Installing or updating plugins is not currently supported.",
        "limitations": ["No plugin-management adapter is installed."],
    },
)


def get_capabilities() -> list[dict[str, Any]]:
    """Return capabilities with implementation and runtime module state separated."""
    from orinoco.runtime_settings import get_runtime_setting

    items = [dict(item, limitations=list(item["limitations"])) for item in _CAPABILITIES]
    for item in items:
        implementation_status = str(item["status"])
        item["implementation_status"] = implementation_status
        if implementation_status != "implemented":
            item["enabled"] = False
            item["status"] = "unavailable"
            continue

        capability_id = str(item["id"])
        if capability_id == "discord.general_support":
            from orinoco.discord.routes import discord_integration_enabled

            enabled = discord_integration_enabled()
        elif capability_id in {"hosting.server_inventory", "hosting.server_resources"}:
            enabled = bool(get_runtime_setting("modules.hosting_support")) and bool(
                str(get_runtime_setting("hosting.panel_url")).strip()
            )
        elif capability_id == "minecraft.public_status":
            enabled = bool(get_runtime_setting("modules.game_server_status"))
        elif capability_id == "pterodactyl.server_power":
            import os
            from cryptography.fernet import Fernet

            encryption_key = os.environ.get("ORINOCO_HOSTING_ENCRYPTION_KEY", "").strip()
            try:
                Fernet(encryption_key.encode("ascii"))
                encryption_key_valid = True
            except (ValueError, UnicodeEncodeError):
                encryption_key_valid = False
            enabled = bool(
                get_runtime_setting("modules.hosting_support")
                and get_runtime_setting("discord.dm_support_enabled")
                and get_runtime_setting("hosting.customer_power_actions")
                and str(get_runtime_setting("hosting.panel_url")).strip()
                and encryption_key_valid
            )
        else:
            enabled = False
        item["enabled"] = enabled
        item["status"] = "available" if enabled else "disabled"
    return items


def get_capability(capability_id: str) -> dict[str, Any] | None:
    """Return one known capability, never a model-created capability."""
    for item in get_capabilities():
        if item["id"] == capability_id:
            return item
    return None


def format_capability_guidance() -> str:
    """Build concise factual prompt guidance from the registry."""
    lines = ["Orinoco capability boundaries (application-controlled; do not claim unsupported actions):"]
    for item in get_capabilities():
        state = {
            "available": "AVAILABLE",
            "disabled": "IMPLEMENTED BUT DISABLED OR NOT CONFIGURED",
            "unavailable": "NOT AVAILABLE",
        }.get(str(item["status"]), "NOT AVAILABLE")
        lines.append(
            f"- {item['label']}: {state}; mode={item['mode']}; "
            f"linked_account_required={str(item['requires_linked_account']).lower()}; "
            f"confirmation_required={str(item['confirmation_required']).lower()}. "
            f"{item['description']}"
        )
        for limitation in item["limitations"]:
            lines.append(f"  Limitation: {limitation}")
    lines.append("Never say an action was performed unless an authorised adapter returned success and a separate verification check passed.")
    return "\n".join(lines)
