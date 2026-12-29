"""Private Discord server manager menu and customer support modal."""

from __future__ import annotations

import asyncio
import logging
import math
import uuid
from datetime import UTC, datetime

import discord
from discord import app_commands

from orinoco.db import (
    get_database_path,
    get_discord_panel_account,
    get_discord_panel_customer_user_id,
)
from orinoco.hosting.context import build_hosting_reference_section
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    configured_panel_origin,
    get_server_egg,
    get_server_file_contents,
    get_server_resources,
    list_accessible_servers,
)
from orinoco.chat.context import detect_message_language
from orinoco.chat.turn import run_chat_turn
from orinoco.runtime_settings import get_runtime_setting
from orinoco.game_servers.evidence import (
    ServerEvidence,
    assess_workload,
    candidate_game_from_egg_name,
)
from orinoco.game_servers.version_evidence import parse_minecraft_java_startup_version
from orinoco.discord.routes import discord_integration_enabled
from orinoco.discord.support_attachments import register_pending_support_upload
from orinoco.knowledge_sources import build_knowledge_reference
from orinoco.hosting.power_actions import (
    PowerActionError,
    approve_and_execute_power_action,
    create_power_action_request,
    reject_power_action_request,
)

logger = logging.getLogger("orinoco.discord.server_manager")


def is_current_information_request(message: str) -> bool:
    """Identify questions that need fresh evidence rather than model memory."""
    import re

    return bool(re.search(
        r"\b(latest|newest|current|recent|up[- ]to[- ]date|release|version|features?|diweddaraf|presennol|rhyddhad|fersiwn)\b",
        message,
        re.IGNORECASE,
    ))

def is_simple_status_request(message: str) -> bool:
    """Recognise a plain status question that can be answered from the fresh Panel snapshot."""
    import re

    # A troubleshooting or action request may mention "running"/"offline"
    # without asking for a status-only answer. Keep those on the full support path.
    if re.search(
        r"\b(why|help|fix|troubleshoot|restart|start|stop|install|configure|update|change)\b"
        r"|\bhow\s+(do|can|should)\b|\bwhat\s+(can|should)\s+i\s+do\b",
        message,
        re.IGNORECASE,
    ):
        return False
    return bool(re.search(
        r"\b(status|state|running|online|offline|server up|server down|statws|rhedeg|ar-lein|all-lein)\b",
        message,
        re.IGNORECASE,
    ))


def _find_authorised_server(
    accessible_servers: object, server_identifier: str
) -> dict[str, object] | None:
    """Return the exact server only when it appears in the authenticated inventory."""
    if not isinstance(accessible_servers, list):
        return None
    for item in accessible_servers:
        if (
            isinstance(item, dict)
            and isinstance(item.get("identifier"), str)
            and item["identifier"] == server_identifier
        ):
            return item
    return None


_SAFE_STATUS_LABELS = {
    "running": "Running",
    "offline": "Offline",
    "starting": "Starting",
    "stopping": "Stopping",
    "installing": "Installing",
    "install_failed": "Installation failed",
    "suspended": "Suspended",
}


def _safe_status_label(value: object) -> str:
    """Map untrusted Panel state text to a fixed, harmless display label."""
    if not isinstance(value, str):
        return "Unknown"
    key = value.strip().casefold().replace("-", "_").replace(" ", "_")
    return _SAFE_STATUS_LABELS.get(key, "Unknown")


def _format_fresh_resource_summary(status: object) -> str:
    """Format only allow-listed live Panel state and well-typed resource fields."""
    if not isinstance(status, dict):
        return "Status: unknown"
    state_text = _safe_status_label(status.get("current_state"))
    resources = status.get("resources")
    if not isinstance(resources, dict):
        resources = {}

    parts = [f"Status: {state_text}"]
    cpu = resources.get("cpu_absolute")
    if (
        isinstance(cpu, (int, float))
        and not isinstance(cpu, bool)
        and math.isfinite(cpu)
        and cpu >= 0
    ):
        parts.append(f"CPU: {cpu:.1f}%")

    memory = resources.get("memory_bytes")
    if (
        isinstance(memory, (int, float))
        and not isinstance(memory, bool)
        and math.isfinite(memory)
        and memory >= 0
    ):
        parts.append(f"Memory: {memory / (1024 * 1024):.0f} MiB")
    return "; ".join(parts)


def _format_simple_status_answer(status: object) -> str:
    """Answer a simple status request only from a fresh, well-formed Panel response."""
    if not isinstance(status, dict):
        return (
            "I couldn't retrieve a fresh live status from the Game Panel just now. "
            "The older menu snapshot may be stale, so I won't present it as current. "
            "Please try again shortly."
        )
    if _safe_status_label(status.get("current_state")) == "Unknown":
        return (
            "The Game Panel responded, but did not provide a reliable current state. "
            "Please try the status check again shortly."
        )
    return "Fresh Game Panel status:\n" + _format_fresh_resource_summary(status)


def register_server_manager(client: discord.Client) -> None:
    """Register a private, owner-bound /server selector with read-only status and Ask Orinoco."""
    tree = client.tree

    @tree.command(name="server", description="Open your private server manager")
    @app_commands.dm_only()
    async def server(interaction: discord.Interaction) -> None:
        if not discord_integration_enabled() or not getattr(client, "dm_support_enabled", False):
            await interaction.response.send_message(
                "Discord DM support is currently disabled.", ephemeral=True
            )
            return
        if not bool(get_runtime_setting("modules.hosting_support")):
            await interaction.response.send_message(
                "Game Panel hosting support is currently disabled by the administrator.",
                ephemeral=True,
            )
            return

        discord_id = str(interaction.user.id)
        linked_user_id = await asyncio.to_thread(
            get_discord_panel_customer_user_id,
            discord_id,
            database_path=get_database_path(),
        )
        if linked_user_id is None:
            await interaction.response.send_message(
                "Link your Cymru Hosting Game Panel account first with /link in this DM.",
                ephemeral=True,
            )
            return
        record = await asyncio.to_thread(
            get_discord_panel_account, discord_id, None,
            database_path=get_database_path(),
        )
        if record is None:
            await interaction.response.send_message(
                "No active Panel account is available. Use /accounts.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            origin = configured_panel_origin()
            if origin != str(record["panel_origin"]):
                raise RuntimeError("Configured Panel origin changed.")
            token = decrypt_client_token(str(record["encrypted_token"]))
            inventory = await list_accessible_servers(origin, token)
        except Exception as exc:
            logger.info("Discord server manager inventory failed (%s).", type(exc).__name__)
            await interaction.followup.send(
                "I couldn't safely retrieve your servers. Check the Panel connection and try again.",
                ephemeral=True,
            )
            return

        if not inventory:
            await interaction.followup.send(
                "No servers are visible to your linked Cymru Hosting Game Panel account.",
                ephemeral=True,
            )
            return

        # Discord string selects allow at most 25 options.
        options = [
            discord.SelectOption(
                label=str(item["name"])[:100],
                value=str(item["identifier"]),
                description=f"Node: {str(item.get('node') or 'Not reported')[:100]}",
            )
            for item in inventory[:25]
        ]
        owner_id = interaction.user.id

        class ServerManagerView(discord.ui.View):
            def __init__(self) -> None:
                super().__init__(timeout=180)
                self.message: discord.Message | None = None
                self.selected_server: dict | None = None
                self.add_item(ServerSelect())

            async def interaction_check(self, component_interaction: discord.Interaction) -> bool:
                if component_interaction.user.id != owner_id:
                    await component_interaction.response.send_message(
                        "This server menu belongs to the customer who opened it.",
                        ephemeral=True,
                    )
                    return False
                return True

            async def on_timeout(self) -> None:
                for child in self.children:
                    child.disabled = True
                if self.message is not None:
                    try:
                        await self.message.edit(view=self)
                    except discord.HTTPException:
                        pass

        class ServerSelect(discord.ui.Select):
            def __init__(self) -> None:
                super().__init__(
                    placeholder="Choose one of your servers…",
                    min_values=1,
                    max_values=1,
                    options=options,
                )

            async def callback(self, component_interaction: discord.Interaction) -> None:
                identifier = self.values[0]
                # Resolve from the fresh inventory captured for this interaction;
                # never trust a server name or identifier supplied in free text.
                selected = next(
                    (item for item in inventory if str(item["identifier"]) == identifier),
                    None,
                )
                if selected is None:
                    await component_interaction.response.send_message(
                        "That server is no longer in the available server list. Run /server again.",
                        ephemeral=True,
                    )
                    return
                # Re-check the current account link and origin before querying status.
                current_user = await asyncio.to_thread(
                    get_discord_panel_customer_user_id, str(owner_id),
                    database_path=get_database_path(),
                )
                current_record = await asyncio.to_thread(
                    get_discord_panel_account, str(owner_id), None,
                    database_path=get_database_path(),
                )
                if current_user is None or current_record is None or str(current_record["panel_account_id"]) != str(record["panel_account_id"]):
                    await component_interaction.response.send_message(
                        "Your linked Panel account changed. Run /server again.",
                        ephemeral=True,
                    )
                    return
                await component_interaction.response.defer(ephemeral=True, thinking=True)
                try:
                    current_origin = configured_panel_origin()
                    if current_origin != str(current_record["panel_origin"]):
                        raise RuntimeError("Panel origin changed.")
                    current_token = decrypt_client_token(str(current_record["encrypted_token"]))
                    status = await get_server_resources(
                        current_origin, current_token, identifier
                    )
                    state = str(status["current_state"]).title()
                    resources = status.get("resources", {})
                    cpu = resources.get("cpu_absolute")
                    memory = resources.get("memory_bytes")
                    detail_lines = [f"**Status:** {state}"]
                    if isinstance(cpu, (int, float)):
                        detail_lines.append(f"**CPU:** {cpu:.1f}%")
                    if isinstance(memory, (int, float)):
                        detail_lines.append(f"**Memory:** {memory / (1024 * 1024):.0f} MiB")
                    status_summary = "; ".join(line.replace("**", "") for line in detail_lines)
                    body = (
                        f"**{selected['name']}**\n"
                        + "\n".join(detail_lines)
                        + "\n\nUse Start, Restart or Stop to manage this service, or Ask Orinoco for support."
                    )
                    view = ServerControlsView(
                        owner_id=owner_id,
                        linked_user_id=current_user,
                        server_name=str(selected["name"]),
                        server_identifier=identifier,
                        status_summary=status_summary,
                    )
                    await component_interaction.followup.send(
                        body, view=view, ephemeral=True
                    )
                except Exception as exc:
                    logger.info("Discord server status lookup failed (%s).", type(exc).__name__)
                    await component_interaction.followup.send(
                        "I couldn't retrieve live status for that server. Please try again.",
                        ephemeral=True,
                    )

        class ServerControlsView(discord.ui.View):
            def __init__(self, *, owner_id: int, linked_user_id: int, server_name: str, server_identifier: str, status_summary: str) -> None:
                super().__init__(timeout=180)
                self.owner_id = owner_id
                self.linked_user_id = linked_user_id
                self.server_name = server_name
                self.server_identifier = server_identifier
                self.status_summary = status_summary

            async def interaction_check(self, interaction: discord.Interaction) -> bool:
                if interaction.user.id != self.owner_id:
                    await interaction.response.send_message("This server menu belongs to the customer who opened it.", ephemeral=True)
                    return False
                return True

            async def _request_power(self, interaction: discord.Interaction, signal: str) -> None:
                await interaction.response.defer(ephemeral=True, thinking=True)
                linked_id = await asyncio.to_thread(
                    get_discord_panel_customer_user_id, str(self.owner_id),
                    database_path=get_database_path(),
                )
                account = await asyncio.to_thread(
                    get_discord_panel_account, str(self.owner_id), None,
                    database_path=get_database_path(),
                )
                if linked_id != self.linked_user_id or account is None:
                    await interaction.followup.send("Your linked Panel account changed. Reopen /server before trying again.", ephemeral=True)
                    return
                try:
                    result = await create_power_action_request(
                        user_id=self.linked_user_id,
                        discord_user_id=str(self.owner_id),
                        message=f"{signal} {self.server_identifier}",
                        database_path=get_database_path(),
                    )
                except PowerActionError as exc:
                    await interaction.followup.send(str(exc), ephemeral=True)
                    return
                except Exception as exc:
                    logger.warning("Server-manager power request failed (%s).", type(exc).__name__)
                    await interaction.followup.send("I couldn't safely prepare that action. No server change was made.", ephemeral=True)
                    return
                if result["status"] != "awaiting_confirmation":
                    await interaction.followup.send(f"{result['message']} Action reference: {result['action_ref']}.", ephemeral=True)
                    return

                approval_id = str(result["approval_id"])
                action_ref = str(result["action_ref"])
                requester_id = str(self.owner_id)
                linked_user_id = self.linked_user_id

                class PowerApprovalView(discord.ui.View):
                    def __init__(self) -> None:
                        super().__init__(timeout=300)
                        self.message: discord.Message | None = None

                    async def interaction_check(self, approval_interaction: discord.Interaction) -> bool:
                        if str(approval_interaction.user.id) != requester_id:
                            await approval_interaction.response.send_message("Only the customer who requested this action can confirm it.", ephemeral=True)
                            return False
                        return True

                    async def _finish(self, approval_interaction: discord.Interaction) -> None:
                        for item in self.children:
                            item.disabled = True
                        if approval_interaction.message is not None:
                            try:
                                await approval_interaction.message.edit(view=self)
                            except discord.HTTPException:
                                logger.info("Could not disable completed server-manager approval buttons.")

                    @discord.ui.button(label="Approve", style=discord.ButtonStyle.success)
                    async def approve_button(self, approval_interaction: discord.Interaction, button: discord.ui.Button) -> None:
                        await approval_interaction.response.defer(ephemeral=True, thinking=True)
                        try:
                            latest_link = await asyncio.to_thread(get_discord_panel_customer_user_id, requester_id, database_path=get_database_path())
                            if latest_link != linked_user_id:
                                raise PowerActionError("Your linked Cymru Hosting Game Panel account is no longer available.")
                            outcome = await approve_and_execute_power_action(
                                approval_id=approval_id, user_id=latest_link,
                                discord_user_id=requester_id, database_path=get_database_path(),
                            )
                            response = f"{outcome['message']} Action reference: {outcome['action_ref']}."
                        except PowerActionError as exc:
                            response = str(exc)
                        except Exception as exc:
                            logger.warning("Server-manager power approval failed (%s).", type(exc).__name__)
                            response = "I couldn't safely confirm the result. Check your Panel before retrying."
                        await self._finish(approval_interaction)
                        await approval_interaction.followup.send(response, ephemeral=True)

                    @discord.ui.button(label="Reject", style=discord.ButtonStyle.danger)
                    async def reject_button(self, approval_interaction: discord.Interaction, button: discord.ui.Button) -> None:
                        await approval_interaction.response.defer(ephemeral=True, thinking=True)
                        try:
                            latest_link = await asyncio.to_thread(get_discord_panel_customer_user_id, requester_id, database_path=get_database_path())
                            if latest_link != linked_user_id:
                                raise PowerActionError("Your linked Cymru Hosting Game Panel account is no longer available.")
                            outcome = await asyncio.to_thread(
                                reject_power_action_request, approval_id=approval_id,
                                user_id=latest_link, discord_user_id=requester_id,
                                database_path=get_database_path(),
                            )
                            response = f"{outcome['message']} Action reference: {outcome['action_ref']}."
                        except PowerActionError as exc:
                            response = str(exc)
                        except Exception as exc:
                            logger.warning("Server-manager power rejection failed (%s).", type(exc).__name__)
                            response = "I couldn't confirm cancellation. Check your action history."
                        await self._finish(approval_interaction)
                        await approval_interaction.followup.send(response, ephemeral=True)

                    async def on_timeout(self) -> None:
                        for item in self.children:
                            item.disabled = True
                        if self.message is not None:
                            try:
                                await self.message.edit(view=self)
                            except discord.HTTPException:
                                pass

                approval_view = PowerApprovalView()
                approval_view.message = await interaction.followup.send(
                    f"**Confirm {signal} for {self.server_name}?** This may interrupt players. No change has been made yet. This confirmation expires in five minutes. Reference: {action_ref}.",
                    view=approval_view, ephemeral=True, wait=True,
                )

            @discord.ui.button(label="Start", style=discord.ButtonStyle.success, emoji="▶️")
            async def start_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
                await self._request_power(interaction, "start")

            @discord.ui.button(label="Restart", style=discord.ButtonStyle.primary, emoji="🔄")
            async def restart_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
                await self._request_power(interaction, "restart")

            @discord.ui.button(label="Stop", style=discord.ButtonStyle.danger, emoji="⏹️")
            async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
                await self._request_power(interaction, "stop")

            @discord.ui.button(label="Ask Orinoco", style=discord.ButtonStyle.secondary, emoji="💬")
            async def ask_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
                await interaction.response.send_modal(ServerHelpModal(
                    owner_id=self.owner_id, linked_user_id=self.linked_user_id,
                    server_name=self.server_name, server_identifier=self.server_identifier,
                    status_summary=self.status_summary,
                ))

        class AskOrinocoView(discord.ui.View):
            def __init__(self, *, owner_id: int, linked_user_id: int, server_name: str, server_identifier: str) -> None:
                super().__init__(timeout=180)
                self.owner_id = owner_id
                self.linked_user_id = linked_user_id
                self.server_name = server_name
                self.server_identifier = server_identifier

            async def interaction_check(self, component_interaction: discord.Interaction) -> bool:
                if component_interaction.user.id != self.owner_id:
                    await component_interaction.response.send_message(
                        "This support menu belongs to the customer who opened it.",
                        ephemeral=True,
                    )
                    return False
                return True

            @discord.ui.button(label="Ask Orinoco", style=discord.ButtonStyle.primary, emoji="💬")
            async def ask_button(
                self, component_interaction: discord.Interaction, button: discord.ui.Button
            ) -> None:
                await component_interaction.response.send_modal(
                    ServerHelpModal(
                        owner_id=self.owner_id,
                        linked_user_id=self.linked_user_id,
                        server_name=self.server_name,
                        server_identifier=self.server_identifier,
                    )
                )

        class ServerHelpModal(discord.ui.Modal, title="Ask Orinoco for server help"):
            request = discord.ui.TextInput(
                label="What would you like help with?",
                placeholder="Describe the issue or change you need…",
                style=discord.TextStyle.paragraph,
                min_length=5,
                max_length=1500,
                required=True,
            )

            def __init__(self, *, owner_id: int, linked_user_id: int, server_name: str, server_identifier: str, status_summary: str) -> None:
                super().__init__(timeout=300)
                self.owner_id = owner_id
                self.linked_user_id = linked_user_id
                self.server_name = server_name
                self.server_identifier = server_identifier
                self.status_summary = status_summary

            async def on_submit(self, modal_interaction: discord.Interaction) -> None:
                if modal_interaction.user.id != self.owner_id:
                    await modal_interaction.response.send_message(
                        "This request does not belong to your Discord account.",
                        ephemeral=True,
                    )
                    return
                await modal_interaction.response.defer(ephemeral=True, thinking=True)
                correlation_id = uuid.uuid4().hex[:12]
                stage = "account_revalidation"
                response_delivery_attempted = False
                try:
                    support_access = await revalidate_support_access(
                        discord_user_id=str(self.owner_id),
                        expected_linked_user_id=self.linked_user_id,
                        server_identifier=self.server_identifier,
                        database_path=get_database_path(),
                        run_sync=asyncio.to_thread,
                        get_linked_user=get_discord_panel_customer_user_id,
                        get_account=get_discord_panel_account,
                        get_panel_origin=configured_panel_origin,
                        decrypt_token=decrypt_client_token,
                        list_servers=list_accessible_servers,
                    )
                    current_user = support_access.linked_user_id
                    current_record = support_access.account
                    current_origin = support_access.panel_origin
                    current_token = support_access.client_token
                except SupportAccessDenied as exc:
                    logger.warning(
                        "Ask Orinoco server support access preflight denied (%s).",
                        str(exc),
                        extra={"event_code": "discord.server_support_failed", "stage": stage, "correlation_id": correlation_id},
                    )
                    await deliver_support_answer(
                        interaction=modal_interaction,
                        content="Your linked Game Panel account or access to that server could not be verified. Please reopen /server and try again.",
                    )
                    return
                except Exception as exc:
                    logger.warning(
                        "Ask Orinoco server support failed at %s (%s).",
                        stage, type(exc).__name__,
                        extra={"event_code": "discord.server_support_failed", "stage": stage, "correlation_id": correlation_id},
                    )
                    await deliver_support_answer(
                        interaction=modal_interaction,
                        content=f"I couldn't verify your linked Game Panel account just now. Please reopen /server and try again. Reference: {correlation_id}.",
                    )
                    return
                prompt = (
                    f"The customer asks for help with their Cymru Hosting Game Panel service '{self.server_name}' "
                    f"(identifier {self.server_identifier}). The verified Panel snapshot when they opened this "
                    f"menu was: {self.status_summary}. This snapshot may now be stale; do not present it as "
                    f"current without refreshing it. The customer asks: {str(self.request.value).strip()}\n\n"
                    "The Game Panel can host many kinds of workloads, including game servers, bots, applications "
                    "and other services. Do not assume this is a game server or Minecraft. The workload type "
                    "is unknown unless the customer or supplied evidence identifies it. Ask what software or "
                    "service they are running when that matters. Treat this as a support request, not permission "
                    "to execute changes. "
                    "The selected server is linked to this customer's Cymru Hosting Game Panel account. Orinoco can "
                    "retrieve live status and request Start, Stop or Restart through dedicated controls, "
                    "each requiring separate customer confirmation and fresh permission checks. This "
                    "support chat cannot execute power actions itself. Do not claim direct console, file, "
                    "plugin, backup or game-setting access. If a power action is requested, direct the "
                    "customer to the server-manager controls. Never claim a change "
                    "has been made unless a separately authorised tool confirms it."
                )
                try:
                    stage = "panel_validation"
                    current_origin = configured_panel_origin()
                    if current_origin != str(current_record["panel_origin"]):
                        raise RuntimeError("Configured Panel origin changed.")
                    current_token = decrypt_client_token(str(current_record["encrypted_token"]))
                    # Re-check that this exact server is still visible to the linked
                    # customer before refreshing or sharing any live resource data.
                    stage = "server_access_revalidation"
                    accessible_servers = await list_accessible_servers(
                        current_origin, current_token
                    )
                    authorised_server = _find_authorised_server(
                        accessible_servers, self.server_identifier
                    )
                    if authorised_server is None:
                        await modal_interaction.followup.send(
                            "I can no longer verify access to that server. Reopen /server and try again.",
                            ephemeral=True,
                        )
                        return

                    # The menu snapshot can be several minutes old. Fetch a fresh
                    # read-only Client API resource snapshot at the point of the
                    # customer's question; this does not invoke any power action.
                    fresh_status = None
                    customer_question = str(self.request.value).strip()
                    stage = "live_resource_refresh"
                    try:
                        fresh_status = await get_server_resources(
                            current_origin, current_token, self.server_identifier
                        )
                    except Exception as exc:
                        # Access to the selected server was just revalidated above.
                        # A transient resource-endpoint failure should not discard the
                        # customer's support question; retain the menu snapshot as stale.
                        logger.info(
                            "Discord live resource refresh unavailable (%s).",
                            type(exc).__name__,
                            extra={
                                "event_code": "discord.live_resource_refresh_unavailable",
                                "stage": stage,
                                "correlation_id": correlation_id,
                            },
                        )
                        fresh_status_summary = (
                            "Live status refresh unavailable. Last verified menu snapshot: "
                            f"{self.status_summary}. Treat this snapshot as potentially stale; "
                            "do not present it as current."
                        )
                    else:
                        fresh_status_summary = _format_fresh_resource_summary(fresh_status)
                    if is_simple_status_request(customer_question):
                        if isinstance(fresh_status, dict):
                            state = fresh_status.get("current_state")
                            if isinstance(state, str) and state.strip():
                                answer = (
                                    "Fresh Game Panel status:\n"
                                    + fresh_status_summary
                                )
                            else:
                                answer = (
                                    "The Game Panel responded, but did not provide a reliable current state. "
                                    "Please try the status check again shortly."
                                )
                        else:
                            answer = (
                                "I couldn't retrieve a fresh live status from the Game Panel just now. "
                                "The older menu snapshot may be stale, so I won't present it as current. "
                                "Please try again shortly."
                            )
                        upload_guidance = ""
                        stage = "support_upload_registration"
                        try:
                            register_pending_support_upload(
                                discord_user_id=str(self.owner_id),
                                linked_user_id=self.linked_user_id,
                                server_name=self.server_name,
                                server_identifier=self.server_identifier,
                                original_request=customer_question,
                            )
                        except Exception as upload_exc:
                            logger.warning(
                                "Ask Orinoco support attachment registration failed (%s).",
                                type(upload_exc).__name__,
                                extra={
                                    "event_code": "discord.server_support_upload_registration_failed",
                                    "stage": stage,
                                    "correlation_id": correlation_id,
                                },
                            )
                        else:
                            upload_guidance = (
                                "\n\nIf you have a small text log or configuration file, "
                                "send it in this DM within 10 minutes and I can inspect it."
                            )
                        stage = "discord_delivery"
                        response_delivery_attempted = True
                        await deliver_support_answer(
                            interaction=modal_interaction,
                            content=answer + upload_guidance + "\n\nNo server changes were made.",
                        )
                        return
                    prompt = prompt.replace(
                        f"{self.status_summary}. This snapshot may now be stale; do not present it as "
                        "current without refreshing it.",
                        fresh_status_summary
                        if fresh_status_summary.startswith("Live status refresh unavailable.")
                        else (
                            f"{fresh_status_summary}. This is a freshly retrieved, read-only Cymru Hosting Game Panel "
                            "resource snapshot. State its values as checked now; do not infer unavailable fields."
                        ),
                    )
                    stage = "server_setup_lookup"
                    server_egg = await lookup_support_setup(
                        panel_origin=current_origin,
                        client_token=current_token,
                        server_identifier=self.server_identifier,
                        fetch_setup=get_server_egg,
                    )
                    workload_reference = None
                    verified_java_workload = False
                    verified_bedrock_workload = False
                    verified_rust_workload = False
                    egg_name = (
                        server_egg.get("name", "").casefold()
                        if server_egg and isinstance(server_egg.get("name"), str)
                        else ""
                    )
                    workload_game = candidate_game_from_egg_name(egg_name) or (
                        "rust" if "rust" in egg_name else None
                    )
                    if workload_game is not None:
                        try:
                            from orinoco.hosting.minecraft_status import (
                                build_pterodactyl_game_server_status_service,
                            )

                            stage = "workload_assessment"
                            assessment = await assess_support_workload(
                                service_factory=build_pterodactyl_game_server_status_service,
                                authenticated_user_id=self.linked_user_id,
                                server_id=self.server_identifier,
                                server_setup=server_egg,
                                game=workload_game,
                                database_path=get_database_path(),
                            )
                        except Exception as exc:
                            logger.warning(
                                "Discord game-server workload assessment was unavailable (%s)",
                                type(exc).__name__,
                                extra={
                                    "event_code": "discord.workload_assessment_unavailable",
                                    "stage": stage,
                                    "correlation_id": correlation_id,
                                },
                            )
                            workload_reference = (
                                "Workload assessment: unknown. The independent live "
                                "protocol check could not be completed; do not infer "
                                "the game or server software."
                            )
                        else:
                            if assessment.status == "identified":
                                verified_java_workload = (
                                    assessment.workload == "minecraft_java"
                                )
                                verified_bedrock_workload = (
                                    assessment.workload == "minecraft_bedrock"
                                )
                                verified_rust_workload = assessment.workload == "rust"
                                if verified_java_workload and is_current_information_request(customer_question):
                                    stage = "startup_log_version_lookup"
                                    try:
                                        startup_log = await get_server_file_contents(
                                            current_origin,
                                            current_token,
                                            self.server_identifier,
                                            "/logs/latest.log",
                                        )
                                        startup_version = parse_minecraft_java_startup_version(startup_log)
                                    except Exception as log_exc:
                                        logger.info(
                                            "Discord startup-log version inspection unavailable (%s).",
                                            type(log_exc).__name__,
                                            extra={
                                                "event_code": "discord.startup_log_version_unavailable",
                                                "stage": stage,
                                                "correlation_id": correlation_id,
                                            },
                                        )
                                    else:
                                        if startup_version:
                                            assessment = assess_workload((
                                                *assessment.evidence,
                                                ServerEvidence(
                                                    kind="reported_version",
                                                    value=startup_version,
                                                    source="server_log",
                                                    observed_at=datetime.now(UTC),
                                                    confidence=0.65,
                                                ),
                                            ))
                                workload_reference = (
                                    "Verified workload assessment: "
                                    + assessment.workload
                                    + (
                                        "; server software: " + assessment.software
                                        if assessment.software else ""
                                    )
                                    + (
                                        "; server-reported game version (unverified): "
                                        + assessment.reported_game_version
                                        if assessment.reported_game_version else ""
                                    )
                                    + ". This classification requires matching "
                                    "authenticated game server setup profile and approved live-protocol evidence. "
                                    "A server-reported version is unverified and must never be treated as the installed version or an update target. "
                                    "No authoritative game or software version has been verified."
                                )
                            else:
                                workload_reference = (
                                    "Workload assessment: unknown. The game server setup metadata and "
                                    "approved live protocol did not provide sufficient "
                                    "independent matching evidence. Do not guess the "
                                    "workload or server software."
                                )
                    if workload_reference:
                        prompt += "\n\n" + workload_reference
                    if server_egg:
                        egg_label = (
                            f"Verified Game Panel server setup profile: {server_egg['name']} "
                            f"(setup profile identifier {server_egg['uuid']}). This identity came from the selected server's authorised Client API details."
                        )
                        prompt += "\n\n" + egg_label
                    else:
                        prompt += (
                            "\n\nGame Panel setup identity: not available from the authorised server details. "
                            "Do not infer the game server setup profile from the server name, Docker image or customer wording."
                        )
                    stage = "hosting_reference_build"
                    reference = await build_hosting_support_reference(
                        builder=build_hosting_reference_section,
                        user_id=self.linked_user_id,
                        message=prompt,
                        database_path=get_database_path(),
                    )
                    stage = "knowledge_reference_build"
                    knowledge_reference = build_knowledge_support_reference(
                        builder=build_knowledge_reference,
                        message=prompt,
                        server_setup=server_egg,
                        database_path=get_database_path(),
                    )
                    references = [item for item in (reference, knowledge_reference) if item]
                    java_release_reference = None
                    bedrock_release_reference = None
                    rust_release_reference = None
                    customer_question = str(self.request.value).strip()
                    if is_current_information_request(customer_question):
                        stage = "release_intelligence_lookup"
                        try:
                            from orinoco.discord.support_releases import (
                                build_verified_release_reference,
                            )

                            release_language = (
                                "cy" if detect_message_language(customer_question) == "cy" else "en"
                            )
                            if verified_java_workload:
                                from orinoco.game_version_intelligence import (
                                    format_java_release_summary,
                                    is_java_release_request,
                                    refresh_java_release_intelligence,
                                )

                                java_release_reference = await build_verified_release_reference(
                                    is_request=is_java_release_request,
                                    refresh=refresh_java_release_intelligence,
                                    format_summary=format_java_release_summary,
                                    database_path=get_database_path(),
                                    question=customer_question,
                                    language=release_language,
                                    title="Verified upstream Minecraft Java release metadata",
                                    source_label="Sources",
                                    source_field="sources",
                                    safety_instruction=(
                                        "Treat these provider fields as authoritative. "
                                        "Do not substitute a model-memory version or claim an update."
                                    ),
                                )
                            elif verified_bedrock_workload:
                                from orinoco.bedrock_version_intelligence import (
                                    format_bedrock_release_summary,
                                    refresh_bedrock_release_intelligence,
                                )
                                from orinoco.discord.game_versions import is_bedrock_release_request

                                bedrock_release_reference = await build_verified_release_reference(
                                    is_request=is_bedrock_release_request,
                                    refresh=refresh_bedrock_release_intelligence,
                                    format_summary=format_bedrock_release_summary,
                                    database_path=get_database_path(),
                                    question=customer_question,
                                    language=release_language,
                                    title="Verified official Minecraft Bedrock release metadata",
                                    source_label="Sources",
                                    source_field="sources",
                                    safety_instruction=(
                                        "Keep client and dedicated-server package versions separate. "
                                        "Never infer a server package version from the client version. "
                                        "Never infer one from the other or claim an update."
                                    ),
                                )
                            elif verified_rust_workload:
                                from orinoco.rust_release_context import (
                                    format_rust_release_summary,
                                    is_rust_release_request,
                                    refresh_rust_release_intelligence,
                                )

                                rust_release_reference = await build_verified_release_reference(
                                    is_request=is_rust_release_request,
                                    refresh=refresh_rust_release_intelligence,
                                    format_summary=format_rust_release_summary,
                                    database_path=get_database_path(),
                                    question=customer_question,
                                    language=release_language,
                                    title="Verified official Rust release/news metadata",
                                    source_label="Source",
                                    source_field="source",
                                    safety_instruction=(
                                        "Do not invent a dotted game version or claim an update."
                                    ),
                                    formatter_accepts_language=False,
                                )
                        except Exception as exc:
                            logger.warning(
                                "Discord game release lookup was unavailable (%s)",
                                type(exc).__name__,
                                extra={
                                    "event_code": "discord.game_release_lookup_failed",
                                    "stage": stage,
                                    "correlation_id": correlation_id,
                                },
                            )
                    if java_release_reference:
                        references.append(java_release_reference)
                    if bedrock_release_reference:
                        references.append(bedrock_release_reference)
                    if rust_release_reference:
                        references.append(rust_release_reference)

                    current_info_request = is_current_information_request(customer_question)
                    current_info_guidance = ""
                    if current_info_request:
                        if java_release_reference:
                            current_info_guidance = (
                                "A live, provider-verified Minecraft Java release result is supplied. "
                                "Use its exact release and Paper stable-build fields, preserve the distinction "
                                "between stable release and snapshot, and state that no server update occurred. "
                                "Do not contradict it with model memory or invent Bedrock information."
                            )
                        elif rust_release_reference:
                            current_info_guidance = (
                                "A verified official Rust/Facepunch announcement is supplied. Use its exact title, "
                                "date, URL and published summary. Do not invent a dotted Rust version number or "
                                "present a future scheduled update as already released. If the customer asks for "
                                "the installed server build, say this announcement feed cannot verify it. "
                                "State that no server update occurred."
                            )
                        elif bedrock_release_reference:
                            current_info_guidance = (
                                "A provider-verified Minecraft Bedrock result is supplied. Use the exact "
                                "published client release and separately reported Windows/Linux dedicated-server "
                                "package versions. Preserve rollout and stale-cache caveats. Never infer a server "
                                "package version from the client version. State that no server update occurred."
                            )
                        else:
                            current_info_guidance = (
                                "The customer is asking for potentially time-sensitive information. "
                                "Use the administrator-approved knowledge excerpts if they directly support the answer, "
                                "and identify their source and fetch date. Do not use model memory as evidence for the "
                                "latest release, version or features. If no relevant trusted excerpt is supplied, say "
                                "you cannot currently verify the latest information and avoid guessing or presenting "
                                "old information as current. Ask the customer to try again after the administrator "
                                "refreshes the trusted source."
                            )
                    # Research and provider calls can take long enough for the customer
                    # to unlink, relink or lose access. Revalidate the same immutable
                    # Discord principal and exact server immediately before any
                    # customer-specific context reaches local inference.
                    stage = "server_access_revalidation"
                    try:
                        final_support_access = await revalidate_support_access(
                            discord_user_id=str(self.owner_id),
                            expected_linked_user_id=self.linked_user_id,
                            server_identifier=self.server_identifier,
                            database_path=get_database_path(),
                            run_sync=asyncio.to_thread,
                            get_linked_user=get_discord_panel_customer_user_id,
                            get_account=get_discord_panel_account,
                            get_panel_origin=configured_panel_origin,
                            decrypt_token=decrypt_client_token,
                            list_servers=list_accessible_servers,
                        )
                        if not same_support_access(support_access, final_support_access):
                            raise SupportAccessDenied("panel_account_changed_during_support")
                    except SupportAccessDenied as access_exc:
                        logger.warning(
                            "Ask Orinoco access changed before model use (%s).",
                            str(access_exc),
                            extra={
                                "event_code": "discord.server_support_failed",
                                "stage": stage,
                                "correlation_id": correlation_id,
                            },
                        )
                        await deliver_support_answer(
                            interaction=modal_interaction,
                            content="Your Game Panel access changed while I was preparing the answer. Please reopen /server and try again.",
                        )
                        return
                    except Exception as access_exc:
                        logger.warning(
                            "Ask Orinoco could not revalidate access before model use (%s).",
                            type(access_exc).__name__,
                            extra={
                                "event_code": "discord.server_support_failed",
                                "stage": stage,
                                "correlation_id": correlation_id,
                            },
                        )
                        await deliver_support_answer(
                            interaction=modal_interaction,
                            content="I couldn't reverify your Game Panel access before preparing the answer. Please reopen /server and try again.",
                        )
                        return

                    stage = "model_generation"
                    turn = await generate_support_answer(run_chat_turn=run_chat_turn,
                        user_id=self.linked_user_id,
                        message=prompt,
                        conversation_id=None,
                        web_search=current_info_request and not (
                            java_release_reference or bedrock_release_reference or rust_release_reference
                        ),
                        database_path=get_database_path(),
                        additional_reference_sections=references or None,
                        additional_system_guidance=(
                            "You are helping a customer with a Cymru Hosting Game Panel service. Cymru Hosting Game Panel can host many workloads, including game servers, bots, applications and other services. Never assume the selected service is a game server or Minecraft; its workload type is unknown unless supplied by the customer or verified evidence. Ask a clarifying question when the workload matters. "
                            "The customer is linked to Cymru Hosting Game Panel. The selected server's verified Panel snapshot at menu-open time is supplied in the user request and may be stale. A supplied verified workload assessment is a bounded read-only classification only; if it says unknown, do not infer the workload. Treat server-reported protocol or startup-log versions only as unverified hints; never promote them to installed-version facts or update targets, and never call the server outdated from these hints alone. The application can fetch live status "
                            "and offers dedicated Start, Stop and Restart controls with separate "
                            "confirmation and fresh permission checks. This chat modal cannot execute "
                            "those actions itself; direct the customer to the controls when appropriate. "
                            "Do not claim direct console, file, plugin, backup or game-setting access. "
                            "Never fabricate file contents, console output, server state or completed actions."
                            + current_info_guidance
                        ),
                        allow_auto_save_memories=False,
                        persist_exchange=False,
                    )
                    answer = str(turn.answer).strip()[:1900] or "I couldn't produce a useful answer. Please try again."
                    upload_guidance = ""
                    stage = "support_upload_registration"
                    try:
                        register_support_upload(
                            register=register_pending_support_upload,
                            discord_user_id=str(self.owner_id),
                            linked_user_id=self.linked_user_id,
                            server_name=self.server_name,
                            server_identifier=self.server_identifier,
                            original_request=str(self.request.value).strip(),
                        )
                    except Exception as upload_exc:
                        logger.warning(
                            "Ask Orinoco support attachment registration failed (%s).",
                            type(upload_exc).__name__,
                            extra={
                                "event_code": "discord.server_support_upload_registration_failed",
                                "stage": stage,
                                "correlation_id": correlation_id,
                            },
                        )
                    else:
                        upload_guidance = (
                            "\n\nIf you have a small text log or configuration file, "
                            "send it in this DM within 10 minutes and I can inspect it."
                        )
                    stage = "discord_delivery"
                    # A delivery timeout can be ambiguous; never send a second,
                    # potentially contradictory response after attempting the answer.
                    response_delivery_attempted = True
                    await deliver_support_answer(
                        interaction=modal_interaction,
                        content=answer + upload_guidance + "\n\nNo server changes were made.",
                    )
                except Exception as exc:
                    logger.warning(
                        "Ask Orinoco server support failed at %s (%s).",
                        stage, type(exc).__name__,
                        extra={"event_code": "discord.server_support_failed", "stage": stage, "correlation_id": correlation_id},
                    )
                    if not response_delivery_attempted:
                        await modal_interaction.followup.send(
                            f"I couldn't complete that support request just now. No server changes were made. Please try again. Reference: {correlation_id}.",
                            ephemeral=True,
                        )

        view = ServerManagerView()
        message = await interaction.followup.send(
            f"**Your server manager** — {record['panel_username']}\n"
            "Choose a server below. This menu is private to you and expires after three minutes.",
            view=view,
            ephemeral=True,
            wait=True,
        )
        view.message = message