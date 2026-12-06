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
        "status": "partial",
        "mode": "conversation",
        "scope": "public_help",
        "requires_linked_account": False,
        "confirmation_required": False,
        "description": "Answer general hosting and game-server questions in approved Discord guild channels. Private DM support is not enabled yet.",
        "limitations": [],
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
        "status": "unavailable",
        "mode": "disabled",
        "scope": "linked_customer_servers",
        "requires_linked_account": True,
        "confirmation_required": True,
        "description": "Customer-requested server power operations are not currently implemented.",
        "limitations": ["No authorised write adapter is installed.", "Must remain unavailable until confirmation, audit and post-action verification are implemented."],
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
    """Return a defensive copy of the fixed, application-owned capability registry."""
    return [dict(item, limitations=list(item["limitations"])) for item in _CAPABILITIES]


def get_capability(capability_id: str) -> dict[str, Any] | None:
    """Return one known capability, never a model-created capability."""
    for item in _CAPABILITIES:
        if item["id"] == capability_id:
            return dict(item, limitations=list(item["limitations"]))
    return None


def format_capability_guidance() -> str:
    """Build concise factual prompt guidance from the registry."""
    lines = ["Orinoco capability boundaries (application-controlled; do not claim unsupported actions):"]
    for item in _CAPABILITIES:
        state = "available" if item["status"] == "implemented" else ("partially available" if item["status"] == "partial" else "NOT AVAILABLE")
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
