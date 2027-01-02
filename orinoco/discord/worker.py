"""Optional Discord text worker. Imported only inside its isolated venv."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from collections import OrderedDict
from typing import Any

import discord
from discord import app_commands

from orinoco.research.presentation import format_research_sources
from orinoco.actions.capabilities import format_capability_guidance
from orinoco.chat.turn import run_chat_turn
from orinoco.chat.context import detect_message_language
from orinoco.llm.ollama import OllamaError
from orinoco.hosting.context import (
    HOSTING_CHAT_GUIDANCE,
    build_hosting_reference_section,
    requires_linked_hosting_account,
)
from orinoco.hosting.adaptive_monitoring import (
    ALLOWED_DIAGNOSTIC_CATEGORIES,
    ApprovalActor,
)
from orinoco.hosting.adaptive_monitoring_store import (
    create_persisted_diagnostic_approval,
    list_diagnostic_approvals,
    revoke_diagnostic_approval,
)
from orinoco.hosting.power_actions import (
    PowerActionError,
    approve_and_execute_power_action,
    create_power_action_request,
    is_power_action_candidate,
    parse_power_action_request,
    reject_power_action_request,
)
from orinoco.hosting.manual_minecraft import (
    build_manual_minecraft_reference,
    format_manual_minecraft_reply,
    parse_manual_minecraft_target,
)
from orinoco.game_servers.discovery import (
    build_game_availability_reference_with_panel,
    format_broad_game_availability_reply,
)
from orinoco.db import (
    claim_discord_hosting_notification,
    acquire_hosting_monitoring_capacity_lease,
    claim_due_discord_server_status_subscriptions,
    disable_discord_server_status_subscription,
    enable_discord_server_status_subscription,
    list_discord_server_status_subscriptions,
    release_hosting_monitoring_capacity_lease,
    set_discord_server_status_message,
    update_hosting_monitoring_provider_state,
    complete_discord_hosting_notification_delivery,
    discord_hosting_notification_lease_is_current,
    suppress_discord_hosting_notification_delivery,
    delete_discord_channel_policy,
    activate_discord_panel_account,
    get_database_path,
    get_discord_channel_policy,
    get_discord_panel_account,
    get_discord_panel_customer_user_id,
    get_or_create_discord_guest_user_id,
    get_discord_guest_conversation_id,
    list_discord_panel_accounts,
    record_discord_panel_link_attempt,
    list_discord_channel_policies,
    save_discord_panel_account,
    unlink_discord_panel_account,
    set_discord_guest_conversation_id,
)
from orinoco.hosting.credentials import (
    HostingCredentialConfigurationError,
    encrypt_client_token,
    decrypt_client_token,
)
from orinoco.hosting.pterodactyl import (
    PterodactylAuthenticationError,
    PterodactylError,
    PterodactylRateLimitError,
    configured_panel_origin,
    get_client_account,
    get_server_resources,
    list_accessible_servers,
)
from orinoco.hosting.application_api import (
    ApplicationAPIConfigurationError,
    configured_operator_panel_origin,
    verify_application_user_identity,
)
from orinoco.discord.ack import DiscordAckSettings, DiscordAckQueueState
from orinoco.discord.support_attachments import handle_pending_support_upload
from orinoco.discord.policy import (
    DiscordRateLimiter,
    channel_policy_allows_message,
    should_handle_message,
    split_discord_message,
)
from orinoco.discord.routes import discord_integration_enabled
from orinoco.heartbeats import discord_queue_status, write_heartbeat
from orinoco.runtime_settings import get_runtime_setting
from orinoco.discord.credentials import get_discord_bot_token
from orinoco.logging_config import configure_logging

from orinoco.discord.server_manager import register_server_manager
from orinoco.discord.staff_manager import register_staff_manager
from orinoco.discord.help import register_public_help_command
from orinoco.discord.status_posts import (
    refresh_status_message,
    sanitize_status_server_name,
    should_defer_status_work,
)
from orinoco.discord.game_versions import build_discord_game_version_context

from orinoco.discord.runtime_status import (
    format_orinoco_runtime_status,
    is_orinoco_runtime_status_request,
)
from orinoco.discord.quick_replies import quick_reply_for_message

configure_logging(log_filename="discord-worker.log")
logger = logging.getLogger("orinoco.discord")
MAX_MESSAGE_CHARS = 1800
MAX_SEEN_MESSAGES = 10_000
MAX_UNLINKED_NOTICES = 10_000
QUEUE_SIZE = int(get_runtime_setting("discord.queue_size"))

def _is_manual_public_minecraft_request(message: str) -> bool:
    """Identify an explicit one-off public status query before hosting-link gating."""
    try:
        return parse_manual_minecraft_target(message) is not None
    except ValueError:
        # An explicit target with an invalid port/address is still a public ping
        # attempt; the status helper returns the safe validation message.
        return True




class OrinocoDiscordClient(discord.Client):
    """Small text-only adapter that calls Orinoco's shared chat-turn service."""

    def __init__(self) -> None:
        policies = list_discord_channel_policies(database_path=get_database_path())
        dm_support_enabled = bool(get_runtime_setting("discord.dm_support_enabled"))
        intents = discord.Intents.default()
        intents.message_content = dm_support_enabled or any(
            bool(item["enabled"]) and item["mode"] == "natural"
            for item in policies
        )
        super().__init__(intents=intents)
        self.dm_support_enabled = dm_support_enabled
        self.tree = app_commands.CommandTree(self)
        self.queue: asyncio.Queue[tuple[discord.Message, asyncio.Event]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.rate_limiter = DiscordRateLimiter(
            user_limit=int(get_runtime_setting("discord.user_rate_limit")),
            channel_limit=int(get_runtime_setting("discord.channel_rate_limit")),
        )
        self.seen_messages: OrderedDict[str, None] = OrderedDict()
        self.unlinked_notices: OrderedDict[str, float] = OrderedDict()
        self.worker_task: asyncio.Task[None] | None = None
        self.message_content_intent = intents.message_content
        self.ack_settings = DiscordAckSettings(
            delay_seconds=float(get_runtime_setting("discord.ack_delay_seconds")),
            processing_message=str(get_runtime_setting("discord.ack_processing_message")),
            queued_message=str(get_runtime_setting("discord.ack_queued_message")),
            error_message=str(get_runtime_setting("discord.ack_error_message")),
            reassurance_enabled=bool(get_runtime_setting("discord.reassurance_enabled")),
            reassurance_delay_seconds=float(get_runtime_setting("discord.reassurance_delay_seconds")),
            reassurance_message_en=str(get_runtime_setting("discord.reassurance_message_en")),
            reassurance_message_cy=str(get_runtime_setting("discord.reassurance_message_cy")),
        )
        self.queue_state = DiscordAckQueueState()
        self.ack_tasks: dict[str, asyncio.Task[None]] = {}
        self.heartbeat_task: asyncio.Task[None] | None = None
        self.notification_task: asyncio.Task[None] | None = None
        self.status_post_task: asyncio.Task[None] | None = None

    async def setup_hook(self) -> None:
        self.worker_task = asyncio.create_task(self._queue_worker(), name="orinoco-discord-queue")
        self.heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(), name="orinoco-discord-heartbeat"
        )
        self.notification_task = asyncio.create_task(
            self._hosting_notification_loop(), name="orinoco-discord-hosting-notifications"
        )
        self.status_post_task = asyncio.create_task(
            self._discord_server_status_loop(), name="orinoco-discord-server-status-posts"
        )
        self._register_commands()
        register_server_manager(self)
        register_staff_manager(self)
        register_public_help_command(self)
        await self.tree.sync()

    async def close(self) -> None:
        """Stop Orinoco-owned background tasks before closing the Discord gateway."""
        background_tasks: list[asyncio.Task[Any]] = []
        if self.heartbeat_task is not None:
            background_tasks.append(self.heartbeat_task)
            self.heartbeat_task = None

        if self.notification_task is not None:
            background_tasks.append(self.notification_task)
            self.notification_task = None

        if self.status_post_task is not None:
            background_tasks.append(self.status_post_task)
            self.status_post_task = None

        acknowledgement_tasks = list(self.ack_tasks.values())
        self.ack_tasks.clear()
        background_tasks.extend(acknowledgement_tasks)
        if self.worker_task is not None:
            background_tasks.append(self.worker_task)
            self.worker_task = None

        for task in background_tasks:
            if not task.done():
                task.cancel()
        if background_tasks:
            await asyncio.gather(*background_tasks, return_exceptions=True)

        # The queue is process-local and will not survive shutdown. Account for
        # every abandoned item so queue state and task accounting remain balanced.
        while True:
            try:
                message, _acknowledgement_ready = self.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            self.queue_state.complete()
            self.queue.task_done()

        await super().close()



    async def _discord_server_status_loop(self) -> None:
        """Refresh explicitly opted-in status messages while the module is enabled."""
        last_heartbeat = 0.0
        while True:
            try:
                enabled = (
                    discord_integration_enabled()
                    and bool(get_runtime_setting("modules.hosting_support"))
                    and bool(get_runtime_setting("discord.status_posts_enabled"))
                )
                if enabled:
                    deferred = should_defer_status_work()
                    now = time.monotonic()
                    if now - last_heartbeat >= 20:
                        try:
                            write_heartbeat(
                                "discord_status_posts",
                                "warning" if deferred else "pass",
                            )
                        except (OSError, ValueError):
                            pass
                        last_heartbeat = now
                    if deferred:
                        await asyncio.sleep(10)
                        continue
                    claims = await asyncio.to_thread(
                        claim_due_discord_server_status_subscriptions,
                        lease_seconds=300,
                        limit=4,
                        max_concurrency=2,
                        database_path=get_database_path(),
                    )
                    if claims:
                        results = await asyncio.gather(
                            *(refresh_status_message(self, item) for item in claims),
                            return_exceptions=True,
                        )
                        for result in results:
                            if isinstance(result, asyncio.CancelledError):
                                raise result
                            if isinstance(result, BaseException):
                                logger.warning(
                                    "Discord status-post refresh failed (%s).",
                                    type(result).__name__,
                                    extra={"event_code": "discord.status_post_refresh_failed"},
                                )
                        continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "Discord status-post scheduler iteration failed (%s).",
                    type(exc).__name__,
                    extra={"event_code": "discord.status_post_scheduler_failed"},
                )
            await asyncio.sleep(10)

    async def _hosting_notification_loop(self) -> None:
        """Deliver opted-in monitoring alerts only as private Discord direct messages."""
        while True:
            try:
                if (
                    discord_integration_enabled()
                    and bool(get_runtime_setting("modules.hosting_support"))
                    and bool(get_runtime_setting("modules.hosting_monitoring"))
                ):
                    for _ in range(5):
                        try:
                            notification = await asyncio.to_thread(
                                claim_discord_hosting_notification,
                                database_path=get_database_path(),
                            )
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            logger.warning(
                                "Private hosting alert claim failed; publisher will retry (%s).",
                                type(exc).__name__,
                            )
                            break
                        if notification is None:
                            break

                        notification_id = int(notification["notification_id"])
                        lease_token = str(notification["discord_delivery_token"])
                        message_sent = False
                        try:
                            current = await asyncio.to_thread(
                                discord_hosting_notification_lease_is_current,
                                notification_id,
                                lease_token,
                                database_path=get_database_path(),
                            )
                            if not current:
                                await asyncio.to_thread(
                                    suppress_discord_hosting_notification_delivery,
                                    notification_id,
                                    lease_token,
                                    database_path=get_database_path(),
                                )
                                continue

                            recipient = await self.fetch_user(int(notification["discord_user_id"]))
                            current = await asyncio.to_thread(
                                discord_hosting_notification_lease_is_current,
                                notification_id,
                                lease_token,
                                database_path=get_database_path(),
                            )
                            if not current:
                                await asyncio.to_thread(
                                    suppress_discord_hosting_notification_delivery,
                                    notification_id,
                                    lease_token,
                                    database_path=get_database_path(),
                                )
                                continue

                            message = f"**{str(notification['title'])[:120]}**\n{str(notification['body'])[:500]}"
                            await recipient.send(
                                message,
                                allowed_mentions=discord.AllowedMentions.none(),
                            )
                            message_sent = True
                            await asyncio.to_thread(
                                complete_discord_hosting_notification_delivery,
                                notification_id,
                                lease_token,
                                delivered=True,
                                database_path=get_database_path(),
                            )
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            logger.info(
                                "Private hosting alert delivery deferred (%s).",
                                type(exc).__name__,
                            )
                            # If Discord accepted the DM but the success marker failed,
                            # do not misclassify it as a send failure. The lease will
                            # expire and a later retry may duplicate the DM, but this
                            # avoids immediately scheduling a second delivery.
                            if not message_sent:
                                try:
                                    await asyncio.to_thread(
                                        complete_discord_hosting_notification_delivery,
                                        notification_id,
                                        lease_token,
                                        delivered=False,
                                        database_path=get_database_path(),
                                    )
                                except asyncio.CancelledError:
                                    raise
                                except Exception as completion_exc:
                                    logger.warning(
                                        "Could not release failed Discord alert lease; it will expire (%s).",
                                        type(completion_exc).__name__,
                                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "Private hosting alert publisher iteration failed; it will retry (%s).",
                    type(exc).__name__,
                )
            await asyncio.sleep(30)

    def _register_commands(self) -> None:
        @self.tree.command(name="link", description="Link a Cymru Hosting Game Panel account to your Discord identity")
        @app_commands.dm_only()
        async def link(interaction: discord.Interaction) -> None:
            """Collect the customer's Panel username and Client API key in a private modal."""
            if not discord_integration_enabled() or not self.dm_support_enabled or not bool(get_runtime_setting("modules.hosting_support")):
                await interaction.response.send_message("Cymru Hosting Game Panel linking is currently disabled by the administrator.", ephemeral=True)
                return

            class PanelLinkModal(discord.ui.Modal, title="Link Cymru Hosting Game Panel account"):
                panel_username = discord.ui.TextInput(
                    label="Game Panel username", placeholder="Your Game Panel username",
                    min_length=3, max_length=32, required=True,
                )
                client_api_key = discord.ui.TextInput(
                    label="Your Cymru Hosting Game Panel Client API key", placeholder="ptlc_…",
                    style=discord.TextStyle.short, min_length=20, max_length=512, required=True,
                )

                async def on_submit(self, modal_interaction: discord.Interaction) -> None:
                    await modal_interaction.response.defer(ephemeral=True, thinking=True)
                    supplied_username = str(self.panel_username.value).strip().lower()
                    token = str(self.client_api_key.value).strip()
                    try:
                        allowed = await asyncio.to_thread(
                            record_discord_panel_link_attempt,
                            str(modal_interaction.user.id),
                            database_path=get_database_path(),
                        )
                        if not allowed:
                            await modal_interaction.followup.send(
                                "Too many linking attempts. Please wait ten minutes before trying again.",
                                ephemeral=True,
                            )
                            return
                        origin = configured_operator_panel_origin()
                        identity = await get_client_account(origin, token)
                        if identity["username"] != supplied_username:
                            raise ValueError("The username does not match the account authenticated by that Client API key.")
                        if not await verify_application_user_identity(identity["id"], identity["username"]):
                            raise ValueError("The Panel account could not be cross-checked. Check the username and ask Cymru Hosting if this continues.")
                        encrypted = encrypt_client_token(token)
                        await asyncio.to_thread(
                            get_or_create_discord_guest_user_id, str(modal_interaction.user.id),
                            database_path=get_database_path(),
                        )
                        await asyncio.to_thread(
                            save_discord_panel_account, str(modal_interaction.user.id),
                            identity["id"], identity["username"], origin, encrypted,
                            database_path=get_database_path(),
                        )
                        accounts = await asyncio.to_thread(
                            list_discord_panel_accounts, str(modal_interaction.user.id),
                            database_path=get_database_path(),
                        )
                        await modal_interaction.followup.send(
                            f"Cymru Hosting Game Panel account {identity['username']} verified and linked. "
                            f"You now have {len(accounts)} linked Panel account(s). "
                            "Use /accounts to view them and /select_account to change the active account.",
                            ephemeral=True,
                        )
                    except (ApplicationAPIConfigurationError, HostingCredentialConfigurationError):
                        logger.error(
                            "Discord Panel linking blocked by operator-side credential configuration.",
                            extra={"event_code": "discord.panel_link.operator_configuration_failed"},
                        )
                        await modal_interaction.followup.send(
                            "Cymru Hosting's account-linking service needs administrator attention. "
                            "Please contact support; your Client API key has not been saved.",
                            ephemeral=True,
                        )
                    except PterodactylAuthenticationError:
                        await modal_interaction.followup.send(
                            "The Client API key was rejected or does not have permission to verify your Panel account. "
                            "Check the key in Cymru Hosting Game Panel and try again; it has not been saved.",
                            ephemeral=True,
                        )
                    except PterodactylError:
                        logger.warning(
                            "Discord Panel link verification could not complete because the Panel request failed.",
                            extra={"event_code": "discord.panel_link.panel_request_failed"},
                        )
                        await modal_interaction.followup.send(
                            "The Panel could not complete account verification just now. "
                            "Please try again later or contact Cymru Hosting support; your key has not been saved.",
                            ephemeral=True,
                        )
                    except Exception as exc:
                        logger.info("Discord Panel link attempt rejected (%s).", type(exc).__name__)
                        await modal_interaction.followup.send(
                            "The username did not match the account authenticated by that Client API key, "
                            "or the account details could not be verified. Check them and try again; your key has not been saved.",
                            ephemeral=True,
                        )
                    finally:
                        token = ""

            await interaction.response.send_modal(PanelLinkModal())

        @self.tree.command(name="accounts", description="List your linked Cymru Hosting Game Panel accounts")
        @app_commands.dm_only()
        async def accounts(interaction: discord.Interaction) -> None:
            if not self.dm_support_enabled:
                await interaction.response.send_message("Discord DM support is currently disabled.", ephemeral=True)
                return
            records = await asyncio.to_thread(
                list_discord_panel_accounts, str(interaction.user.id), database_path=get_database_path()
            )
            if not records:
                reply = "No Cymru Hosting Game Panel accounts are linked yet. Use /link in this DM to connect one."
            else:
                reply = "**Your linked Cymru Hosting Game Panel accounts**\n" + "\n".join(
                    f"{'DEFAULT · ' if item['is_default'] else ''}{item['panel_username']}" for item in records
                )
                reply += "\nUse /select_account to choose which account Orinoco uses."
            await interaction.response.send_message(reply, ephemeral=True)

        @self.tree.command(name="select_account", description="Choose your active Cymru Hosting Game Panel account")
        @app_commands.dm_only()
        @app_commands.describe(username="The exact Panel username shown by /accounts")
        async def select_account(interaction: discord.Interaction, username: str) -> None:
            if not self.dm_support_enabled:
                await interaction.response.send_message("Discord DM support is currently disabled.", ephemeral=True)
                return
            discord_id = str(interaction.user.id)
            records = await asyncio.to_thread(list_discord_panel_accounts, discord_id, database_path=get_database_path())
            matches = [item for item in records if item["panel_username"].lower() == username.strip().lower()]
            if len(matches) != 1:
                await interaction.response.send_message("I couldn't find one matching linked account. Use /accounts and enter the exact username.", ephemeral=True)
                return
            item = matches[0]
            account_id = str(item["panel_account_id"])
            changed = await asyncio.to_thread(
                activate_discord_panel_account, discord_id, account_id, database_path=get_database_path()
            )
            if not changed:
                await interaction.response.send_message("That account is no longer linked. Use /accounts to refresh.", ephemeral=True)
                return
            await interaction.response.send_message(
                f"{item['panel_username']} is now your active Panel account. Pending server confirmations have been invalidated.",
                ephemeral=True,
            )

        @self.tree.command(name="servers", description="List servers visible to your active Cymru Hosting Game Panel account")
        @app_commands.dm_only()
        async def servers(interaction: discord.Interaction) -> None:
            if not self.dm_support_enabled:
                await interaction.response.send_message("Discord DM support is currently disabled.", ephemeral=True)
                return
            if not bool(get_runtime_setting("modules.hosting_support")):
                await interaction.response.send_message("Cymru Hosting Game Panel support is currently disabled by the administrator.", ephemeral=True)
                return
            discord_id = str(interaction.user.id)
            user_id = await asyncio.to_thread(get_discord_panel_customer_user_id, discord_id, database_path=get_database_path())
            if user_id is None:
                await interaction.response.send_message("Link a Cymru Hosting Game Panel account first with /link.", ephemeral=True)
                return
            record = await asyncio.to_thread(get_discord_panel_account, discord_id, None, database_path=get_database_path())
            if record is None:
                await interaction.response.send_message("No active Panel account is available. Use /accounts.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                from orinoco.hosting.credentials import decrypt_client_token
                current_origin = configured_panel_origin()
                if current_origin != str(record["panel_origin"]):
                    raise RuntimeError("The administrator Panel URL has changed. Please unlink and relink this Panel account.")
                token_value = decrypt_client_token(str(record["encrypted_token"]))
                inventory = await list_accessible_servers(current_origin, token_value)
                reply = f"Servers visible to {record['panel_username']}\n" + (
                    "\n".join(f"- {item['name']} ({item['identifier']})" for item in inventory)
                    if inventory else "No servers were returned for this account."
                )
            except Exception as exc:
                logger.info("Discord Panel server listing failed (%s).", type(exc).__name__)
                reply = "I couldn't retrieve the server list safely. Check the Panel connection and try again."
            await interaction.followup.send(reply[:1800], ephemeral=True)

        @self.tree.command(
            name="diagnostics_approve",
            description="Approve time-limited enhanced diagnostics for one of your servers",
        )
        @app_commands.dm_only()
        @app_commands.describe(
            server_identifier="Exact server identifier shown by /servers",
            reason="Why enhanced diagnostics are needed (max 500 characters)",
            categories="Comma-separated category names; see the supported list in the response",
            duration_hours="Approval duration from 1 to 168 hours",
        )
        async def diagnostics_approve(
            interaction: discord.Interaction,
            server_identifier: str,
            reason: str,
            categories: str,
            duration_hours: app_commands.Range[int, 1, 168] = 24,
        ) -> None:
            """Grant explicit, bounded consent only after a fresh Panel owner check."""
            if (
                not discord_integration_enabled()
                or not self.dm_support_enabled
                or not bool(get_runtime_setting("modules.hosting_support"))
            ):
                await interaction.response.send_message(
                    "Enhanced diagnostics approval is currently unavailable. Nothing has been enabled.",
                    ephemeral=True,
                )
                return
            if (
                not server_identifier.isascii()
                or not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier)
                or not reason.strip()
                or len(reason.strip()) > 500
                or len(categories) > 256
            ):
                await interaction.response.send_message(
                    "Enter a valid server identifier and a reason of 1–500 characters.",
                    ephemeral=True,
                )
                return
            safe_reason = re.sub(r"[\x00-\x1f\x7f]+", " ", reason).strip()
            selected_categories = frozenset(
                item.strip().casefold() for item in categories.split(",") if item.strip()
            )
            if (
                not selected_categories
                or len(selected_categories) > len(ALLOWED_DIAGNOSTIC_CATEGORIES)
                or not selected_categories <= ALLOWED_DIAGNOSTIC_CATEGORIES
            ):
                allowed = ", ".join(sorted(ALLOWED_DIAGNOSTIC_CATEGORIES))
                await interaction.response.send_message(
                    f"Choose one or more supported categories: {allowed}. Nothing has been enabled.",
                    ephemeral=True,
                )
                return

            discord_id = str(interaction.user.id)
            tenant_user_id = await asyncio.to_thread(
                get_discord_panel_customer_user_id,
                discord_id,
                database_path=get_database_path(),
            )
            record = await asyncio.to_thread(
                get_discord_panel_account,
                discord_id,
                None,
                database_path=get_database_path(),
            )
            if tenant_user_id is None or record is None:
                await interaction.response.send_message(
                    "Link your Cymru Hosting Game Panel account privately with /link first.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                current_origin = configured_panel_origin()
                if current_origin != str(record["panel_origin"]):
                    raise RuntimeError("The configured Game Panel URL changed.")
                token_value = decrypt_client_token(str(record["encrypted_token"]))
                inventory = await list_accessible_servers(current_origin, token_value)
                matches = [
                    item for item in inventory
                    if item.get("identifier") == server_identifier
                ]
                if len(matches) != 1:
                    await interaction.followup.send(
                        "That server is not visible to the currently linked Panel account. No approval was saved.",
                        ephemeral=True,
                    )
                    return
                if matches[0].get("is_server_owner") is not True:
                    await interaction.followup.send(
                        "Only the verified Game Panel server owner can approve enhanced diagnostics. "
                        "A sub-user with shared access cannot grant this consent.",
                        ephemeral=True,
                    )
                    return

                # Revalidate the linked identity and selected Panel credential after
                # the network request, immediately before persisting the approval.
                current_user_id = await asyncio.to_thread(
                    get_discord_panel_customer_user_id,
                    discord_id,
                    database_path=get_database_path(),
                )
                current_record = await asyncio.to_thread(
                    get_discord_panel_account,
                    discord_id,
                    None,
                    database_path=get_database_path(),
                )
                if (
                    current_user_id != tenant_user_id
                    or current_record is None
                    or str(current_record["panel_account_id"]) != str(record["panel_account_id"])
                    or str(current_record["panel_origin"]) != str(record["panel_origin"])
                    or str(current_record["encrypted_token"]) != str(record["encrypted_token"])
                ):
                    await interaction.followup.send(
                        "Your linked Panel account changed during verification. Nothing was approved; try again.",
                        ephemeral=True,
                    )
                    return

                approval = await asyncio.to_thread(
                    create_persisted_diagnostic_approval,
                    tenant_id=tenant_user_id,
                    approver_user_id=tenant_user_id,
                    actor=ApprovalActor.OWNER,
                    server_identifier=server_identifier,
                    reason=safe_reason,
                    categories=selected_categories,
                    duration=timedelta(hours=int(duration_hours)),
                    expected_panel_origin=str(record["panel_origin"]),
                    expected_encrypted_token=str(record["encrypted_token"]),
                    customer_consent_required=True,
                    database_path=get_database_path(),
                )
                await interaction.followup.send(
                    "**Enhanced diagnostics consent saved**\n"
                    f"Server: {server_identifier}\n"
                    f"Reason: {discord.utils.escape_mentions(safe_reason)}\n"
                    f"Categories: {', '.join(sorted(selected_categories))}\n"
                    f"Expires: {approval.expires_at.isoformat()}\n"
                    "This records consent only. Enhanced collection remains disabled until the "
                    "separate collector and safety checks are released. Consent will not renew automatically.",
                    ephemeral=True,
                )
            except (PterodactylError, RuntimeError, PermissionError, ValueError) as exc:
                logger.info("Discord diagnostic consent request failed (%s).", type(exc).__name__)
                await interaction.followup.send(
                    "I couldn't verify ownership and save consent safely. Nothing has been enabled; "
                    "check your Game Panel link or contact support.",
                    ephemeral=True,
                )

        @self.tree.command(
            name="diagnostics_revoke",
            description="Revoke one of your enhanced diagnostics approvals",
        )
        @app_commands.dm_only()
        @app_commands.describe(approval_id="Approval reference shown by /diagnostics_status")
        async def diagnostics_revoke(
            interaction: discord.Interaction,
            approval_id: str,
        ) -> None:
            if not self.dm_support_enabled:
                await interaction.response.send_message(
                    "Discord DM support is currently disabled.", ephemeral=True
                )
                return
            tenant_user_id = await asyncio.to_thread(
                get_discord_panel_customer_user_id,
                str(interaction.user.id),
                database_path=get_database_path(),
            )
            if tenant_user_id is None:
                await interaction.response.send_message(
                    "No linked Game Panel account was found.", ephemeral=True
                )
                return
            approvals = await asyncio.to_thread(
                list_diagnostic_approvals,
                tenant_id=tenant_user_id,
                limit=200,
                include_inactive=True,
                database_path=get_database_path(),
            )
            if not any(item["approval_id"] == approval_id for item in approvals):
                await interaction.response.send_message(
                    "That approval reference does not belong to your linked account.", ephemeral=True
                )
                return
            revoked = await asyncio.to_thread(
                revoke_diagnostic_approval,
                approval_id=approval_id,
                requester_user_id=tenant_user_id,
                database_path=get_database_path(),
            )
            await interaction.response.send_message(
                "Enhanced diagnostics consent revoked. Collection remains disabled and will not resume automatically."
                if revoked else "That approval is already revoked or inactive.",
                ephemeral=True,
            )

        @self.tree.command(
            name="diagnostics_status",
            description="View your enhanced diagnostics approvals and expiry times",
        )
        @app_commands.dm_only()
        async def diagnostics_status(interaction: discord.Interaction) -> None:
            if not self.dm_support_enabled:
                await interaction.response.send_message(
                    "Discord DM support is currently disabled.", ephemeral=True
                )
                return
            tenant_user_id = await asyncio.to_thread(
                get_discord_panel_customer_user_id,
                str(interaction.user.id),
                database_path=get_database_path(),
            )
            if tenant_user_id is None:
                await interaction.response.send_message(
                    "No linked Game Panel account was found.", ephemeral=True
                )
                return
            approvals = await asyncio.to_thread(
                list_diagnostic_approvals,
                tenant_id=tenant_user_id,
                limit=50,
                include_inactive=True,
                database_path=get_database_path(),
            )
            if not approvals:
                reply = "You have no enhanced diagnostics approvals."
            else:
                lines = []
                for item in approvals:
                    state = "revoked" if item["revoked_at"] else "expired" if item["expires_at"] <= datetime.now(UTC).isoformat() else "active"
                    lines.append(
                        f"• {item['server_identifier']} — {state}; expires {item['expires_at']}\n"
                        f"  Approval reference: {item['approval_id']}\n"
                        f"  Categories: {', '.join(item['categories'])}"
                    )
                reply = "**Your enhanced diagnostics approvals**\n" + "\n".join(lines)
            await interaction.response.send_message(reply[:1800], ephemeral=True)

        @self.tree.command(
            name="share_servers",
            description="Preview your server names and explicitly choose whether to share them here",
        )
        @app_commands.guild_only()
        async def share_servers(interaction: discord.Interaction) -> None:
            """Let a linked owner explicitly publish a minimal server-name list to this channel."""
            if not discord_integration_enabled() or not bool(get_runtime_setting("modules.hosting_support")):
                await interaction.response.send_message(
                    "Cymru Hosting Game Panel support is currently disabled by the administrator.",
                    ephemeral=True,
                )
                return
            discord_id = str(interaction.user.id)
            linked_user_id = await asyncio.to_thread(
                get_discord_panel_customer_user_id, discord_id, database_path=get_database_path()
            )
            if linked_user_id is None:
                await interaction.response.send_message(
                    "Link your Cymru Hosting Game Panel account privately with /link in a DM before sharing server information.",
                    ephemeral=True,
                )
                return
            record = await asyncio.to_thread(
                get_discord_panel_account, discord_id, None, database_path=get_database_path()
            )
            if record is None:
                await interaction.response.send_message(
                    "No active Panel account is available. Use /accounts in a DM.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                from orinoco.hosting.credentials import decrypt_client_token
                current_origin = configured_panel_origin()
                if current_origin != str(record["panel_origin"]):
                    raise RuntimeError("The configured Panel URL changed.")
                token_value = decrypt_client_token(str(record["encrypted_token"]))
                inventory = await list_accessible_servers(current_origin, token_value)
                names = [
                    str(item["name"]).strip()[:100]
                    for item in inventory
                    if isinstance(item.get("name"), str) and str(item["name"]).strip()
                ][:50]
            except Exception as exc:
                logger.info("Discord public server-share preview failed (%s).", type(exc).__name__)
                await interaction.followup.send(
                    "I couldn't safely prepare a server-sharing preview. Nothing was shared.",
                    ephemeral=True,
                )
                return

            preview = (
                "**Private preview — nothing has been shared.**\n"
                + (("\n".join(f"• {name}" for name in names)) if names else "No servers were returned.")
                + "\n\nOnly the server names shown above will be published. Resource usage, identifiers, "
                  "account details and credentials are never included. Confirm below to post this list "
                  "in the channel where you ran /share_servers."
            )

            class ServerShareView(discord.ui.View):
                def __init__(self) -> None:
                    super().__init__(timeout=120)
                    self.owner_id = interaction.user.id
                    self.panel_account_id = str(record["panel_account_id"])
                    self.destination_channel_id = interaction.channel_id

                @discord.ui.button(label="Publish server names here", style=discord.ButtonStyle.success)
                async def publish(
                    self, button: discord.ui.Button, confirm_interaction: discord.Interaction
                ) -> None:
                    if confirm_interaction.user.id != self.owner_id:
                        await confirm_interaction.response.send_message(
                            "Only the linked account owner who requested this preview can publish it.",
                            ephemeral=True,
                        )
                        return
                    await confirm_interaction.response.defer(ephemeral=True, thinking=True)
                    current_user = await asyncio.to_thread(
                        get_discord_panel_customer_user_id,
                        str(confirm_interaction.user.id),
                        database_path=get_database_path(),
                    )
                    current_record = await asyncio.to_thread(
                        get_discord_panel_account,
                        str(confirm_interaction.user.id),
                        None,
                        database_path=get_database_path(),
                    )
                    if (
                        current_user is None
                        or current_record is None
                        or str(current_record["panel_account_id"]) != self.panel_account_id
                        or str(current_record["panel_origin"]) != str(record["panel_origin"])
                    ):
                        await confirm_interaction.followup.send(
                            "Your active linked Panel account changed. Nothing was shared; run /share_servers again.",
                            ephemeral=True,
                        )
                        self.stop()
                        return
                    try:
                        latest_origin = configured_panel_origin()
                        if latest_origin != str(current_record["panel_origin"]):
                            raise RuntimeError("The configured Panel URL changed.")
                        latest_token = decrypt_client_token(str(current_record["encrypted_token"]))
                        latest_inventory = await list_accessible_servers(latest_origin, latest_token)
                        latest_names = [
                            str(item["name"]).strip()[:100]
                            for item in latest_inventory
                            if isinstance(item.get("name"), str) and str(item["name"]).strip()
                        ][:50]
                        channel = confirm_interaction.guild.get_channel(self.destination_channel_id) if confirm_interaction.guild else None
                        if channel is None or not hasattr(channel, "send"):
                            raise RuntimeError("The original channel is no longer available.")
                        body = (
                            f"**Server names shared by {confirm_interaction.user.mention}:**\n"
                            + ("\n".join(f"• {name}" for name in latest_names) if latest_names else "No servers were returned.")
                        )
                        await channel.send(
                            body[:1800],
                            allowed_mentions=discord.AllowedMentions.none(),
                        )
                    except Exception as exc:
                        logger.info("Discord public server-share confirmation failed (%s).", type(exc).__name__)
                        await confirm_interaction.followup.send(
                            "I couldn't publish the latest server list safely. Nothing was shared.",
                            ephemeral=True,
                        )
                        self.stop()
                        return
                    await confirm_interaction.followup.send(
                        "Your server names have been shared in the original channel. No resource or account details were included.",
                        ephemeral=True,
                    )
                    self.stop()

                @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
                async def cancel(
                    self, cancel_interaction: discord.Interaction, button: discord.ui.Button
                ) -> None:
                    if cancel_interaction.user.id != self.owner_id:
                        await cancel_interaction.response.send_message(
                            "Only the person who requested this preview can cancel it.",
                            ephemeral=True,
                        )
                        return
                    await cancel_interaction.response.edit_message(
                        content="Server sharing cancelled. Nothing was published.",
                        view=None,
                    )
                    self.stop()

            await interaction.followup.send(preview[:1800], ephemeral=True, view=ServerShareView())

        @self.tree.command(
            name="status_post",
            description="Create one automatically updating server status message in this channel",
        )
        @app_commands.guild_only()
        @app_commands.describe(server_identifier="Exact server identifier shown by /servers in a DM")
        async def status_post(interaction: discord.Interaction, server_identifier: str) -> None:
            if (
                not discord_integration_enabled()
                or not bool(get_runtime_setting("modules.hosting_support"))
                or not bool(get_runtime_setting("discord.status_posts_enabled"))
            ):
                await interaction.response.send_message(
                    "Discord server status posts are currently disabled by the administrator.",
                    ephemeral=True,
                )
                return
            channel = interaction.channel
            if not isinstance(channel, discord.TextChannel) or interaction.guild is None:
                await interaction.response.send_message(
                    "Run this command in a standard text channel where the bot can send and edit messages.",
                    ephemeral=True,
                )
                return
            bot_member = interaction.guild.me
            permissions = channel.permissions_for(bot_member) if bot_member else None
            if permissions is None or not (
                permissions.view_channel
                and permissions.send_messages
                and permissions.read_message_history
            ):
                await interaction.response.send_message(
                    "Orinoco needs permission to view this channel, send messages and read message history.",
                    ephemeral=True,
                )
                return
            discord_id = str(interaction.user.id)
            user_id = await asyncio.to_thread(
                get_discord_panel_customer_user_id,
                discord_id,
                database_path=get_database_path(),
            )
            account = await asyncio.to_thread(
                get_discord_panel_account,
                discord_id,
                None,
                database_path=get_database_path(),
            )
            if user_id is None or account is None:
                await interaction.response.send_message(
                    "Link your Cymru Hosting Game Panel account privately with /link in a DM first.",
                    ephemeral=True,
                )
                return
            if not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
                await interaction.response.send_message(
                    "That server identifier is not valid. Use /servers in a DM to copy the exact identifier.",
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            subscription = None
            post = None
            capacity_token = None
            try:
                capacity_token = await asyncio.to_thread(
                    acquire_hosting_monitoring_capacity_lease,
                    user_id,
                    server_identifier,
                    lease_seconds=180,
                    database_path=get_database_path(),
                )
                if capacity_token is None:
                    await interaction.followup.send(
                        "The shared Game Panel API capacity is busy or rate-limited. No status post was created; try again shortly.",
                        ephemeral=True,
                    )
                    return
                current_origin = configured_panel_origin()
                if current_origin != str(account["panel_origin"]):
                    raise RuntimeError("The configured Game Panel URL changed.")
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
                    await interaction.followup.send(
                        "I couldn't find that server in your current linked Game Panel account. Nothing was posted.",
                        ephemeral=True,
                    )
                    return
                existing = await asyncio.to_thread(
                    list_discord_server_status_subscriptions,
                    discord_user_id=discord_id,
                    guild_id=str(interaction.guild_id),
                    database_path=get_database_path(),
                )
                if any(
                    item["enabled"]
                    and item["message_id"] is not None
                    and str(item["channel_id"]) == str(interaction.channel_id)
                    and str(item["panel_account_id"]) == str(account["panel_account_id"])
                    and str(item["server_identifier"]) == server_identifier
                    for item in existing
                ):
                    await interaction.followup.send(
                        "You're already tracking that server in this channel. Use /status_post_off to stop it first.",
                        ephemeral=True,
                    )
                    return

                current_state = "inconclusive"
                try:
                    initial = await get_server_resources(current_origin, token, server_identifier)
                    await asyncio.to_thread(
                        update_hosting_monitoring_provider_state,
                        failed=False,
                        database_path=get_database_path(),
                    )
                    if initial.get("current_state") in {"running", "offline"}:
                        current_state = str(initial["current_state"])
                except PterodactylRateLimitError as exc:
                    retry_seconds = max(1, min(3600, int(exc.retry_after_seconds or 60)))
                    await asyncio.to_thread(
                        update_hosting_monitoring_provider_state,
                        retry_after_until=datetime.now(UTC) + timedelta(seconds=retry_seconds),
                        failed=True,
                        database_path=get_database_path(),
                    )
                    await interaction.followup.send(
                        "The Game Panel is temporarily rate-limiting status requests. Nothing was posted; try again shortly.",
                        ephemeral=True,
                    )
                    return
                except PterodactylAuthenticationError:
                    await interaction.followup.send(
                        "The linked Game Panel key cannot read this server's status. Nothing was posted; check the account permissions and try again.",
                        ephemeral=True,
                    )
                    return
                except PterodactylError as exc:
                    await asyncio.to_thread(
                        update_hosting_monitoring_provider_state,
                        failed=True,
                        database_path=get_database_path(),
                    )
                    logger.info(
                        "Initial Discord status-post Panel check failed (%s).",
                        type(exc).__name__,
                        extra={"event_code": "discord.status_post_initial_check_failed"},
                    )
                except Exception as exc:
                    logger.info(
                        "Initial Discord status-post check unavailable (%s).",
                        type(exc).__name__,
                        extra={"event_code": "discord.status_post_initial_check_unavailable"},
                    )
                current_user = await asyncio.to_thread(
                    get_discord_panel_customer_user_id,
                    discord_id,
                    database_path=get_database_path(),
                )
                current_account = await asyncio.to_thread(
                    get_discord_panel_account,
                    discord_id,
                    str(account["panel_account_id"]),
                    database_path=get_database_path(),
                )
                if (
                    current_user != user_id
                    or current_account is None
                    or str(current_account["panel_origin"]) != current_origin
                    or str(current_account["encrypted_token"]) != str(account["encrypted_token"])
                ):
                    await interaction.followup.send(
                        "Your linked Game Panel account changed during setup. Nothing was posted; please try again.",
                        ephemeral=True,
                    )
                    return
                now = datetime.now(UTC)
                server_name = sanitize_status_server_name(target.get("name"))
                clean_name = discord.utils.escape_mentions(
                    discord.utils.escape_markdown(server_name)
                )
                initial_state = (
                    "online" if current_state == "running"
                    else "offline" if current_state == "offline"
                    else "inconclusive"
                )
                if current_state == "running":
                    initial_label = "Running 🟢"
                elif current_state == "offline":
                    initial_label = "Stopped 🔴"
                else:
                    initial_label = "Temporarily unavailable ⚪ (not marked stopped)"
                subscription = await asyncio.to_thread(
                    enable_discord_server_status_subscription,
                    discord_user_id=discord_id,
                    user_id=user_id,
                    guild_id=str(interaction.guild_id),
                    channel_id=str(interaction.channel_id),
                    panel_account_id=str(account["panel_account_id"]),
                    server_identifier=server_identifier,
                    server_name=server_name,
                    initial_state=initial_state,
                    database_path=get_database_path(),
                )
                initial_success_line = (
                    "\nLast confirmed Panel check: <t:" + str(int(now.timestamp())) + ":R>"
                    if initial_state in {"online", "offline"}
                    else "\nLast confirmed Panel check: not yet available"
                )
                post = await channel.send(
                    "**Cymru Hosting server status**\n"
                    + clean_name
                    + "\n**Game Panel process:** " + initial_label
                    + initial_success_line
                    + "\nThis reports the Game Panel process state, not external game connectivity."
                    + "\nThis message updates automatically. Only the customer who enabled it can stop it with /status_post_off.",
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                stored = await asyncio.to_thread(
                    set_discord_server_status_message,
                    subscription_id=int(subscription["subscription_id"]),
                    discord_user_id=discord_id,
                    guild_id=str(interaction.guild_id),
                    message_id=str(post.id),
                    database_path=get_database_path(),
                )
                if not stored:
                    await post.delete()
                    await asyncio.to_thread(
                        disable_discord_server_status_subscription,
                        subscription_id=int(subscription["subscription_id"]),
                        discord_user_id=discord_id,
                        guild_id=str(interaction.guild_id),
                        database_path=get_database_path(),
                    )
                    await interaction.followup.send(
                        "I couldn't safely save the status message. No tracking was left enabled.",
                        ephemeral=True,
                    )
                    return
                await interaction.followup.send(
                    "Status tracking is enabled. Orinoco will update that one message every five minutes or longer when the service is busy or recovering.",
                    ephemeral=True,
                )
            except asyncio.CancelledError:
                raise
            except PterodactylRateLimitError as exc:
                retry_seconds = max(1, min(3600, int(exc.retry_after_seconds or 60)))
                await asyncio.to_thread(
                    update_hosting_monitoring_provider_state,
                    retry_after_until=datetime.now(UTC) + timedelta(seconds=retry_seconds),
                    failed=True,
                    database_path=get_database_path(),
                )
                await interaction.followup.send(
                    "The Game Panel is temporarily rate-limiting status requests. Nothing was posted; try again shortly.",
                    ephemeral=True,
                )
            except PterodactylAuthenticationError:
                await interaction.followup.send(
                    "The linked Game Panel key could not authenticate. No status post was created; check the account permissions and try again.",
                    ephemeral=True,
                )
            except PterodactylError as exc:
                await asyncio.to_thread(
                    update_hosting_monitoring_provider_state,
                    failed=True,
                    database_path=get_database_path(),
                )
                logger.info(
                    "Discord status-post inventory check failed (%s).",
                    type(exc).__name__,
                    extra={"event_code": "discord.status_post_inventory_check_failed"},
                )
                await interaction.followup.send(
                    "The Game Panel status is temporarily unavailable. No status post was created; try again shortly.",
                    ephemeral=True,
                )
            except Exception as exc:
                if subscription is not None:
                    try:
                        await asyncio.to_thread(
                            disable_discord_server_status_subscription,
                            subscription_id=int(subscription["subscription_id"]),
                            discord_user_id=discord_id,
                            guild_id=str(interaction.guild_id),
                            database_path=get_database_path(),
                        )
                    except Exception:
                        logger.warning(
                            "Discord status-post setup rollback failed.",
                            extra={"event_code": "discord.status_post_setup_rollback_failed"},
                        )
                if post is not None:
                    try:
                        await post.delete()
                    except Exception:
                        try:
                            await post.edit(
                                content="**Cymru Hosting server status**\nTracking was not enabled. This message will not be updated.",
                                allowed_mentions=discord.AllowedMentions.none(),
                            )
                        except Exception:
                            pass
                logger.info(
                    "Discord status-post setup failed (%s).",
                    type(exc).__name__,
                    extra={"event_code": "discord.status_post_setup_failed"},
                )
                await interaction.followup.send(
                    "I couldn't safely enable that status post. Check your linked Game Panel account and channel permissions, then try again.",
                    ephemeral=True,
                )
            finally:
                if capacity_token is not None:
                    await asyncio.to_thread(
                        release_hosting_monitoring_capacity_lease,
                        capacity_token,
                        database_path=get_database_path(),
                    )

        @self.tree.command(
            name="status_post_off",
            description="Stop your automatically updating server status message in this channel",
        )
        @app_commands.guild_only()
        @app_commands.describe(server_identifier="Exact server identifier shown by /servers in a DM")
        async def status_post_off(interaction: discord.Interaction, server_identifier: str) -> None:
            if interaction.guild is None or not isinstance(interaction.channel, discord.TextChannel):
                await interaction.response.send_message(
                    "Run this command in the text channel containing your status message.",
                    ephemeral=True,
                )
                return
            if not re.fullmatch(r"[A-Za-z0-9]{1,64}", server_identifier):
                await interaction.response.send_message("That server identifier is not valid.", ephemeral=True)
                return
            discord_id = str(interaction.user.id)
            records = await asyncio.to_thread(
                list_discord_server_status_subscriptions,
                discord_user_id=discord_id,
                guild_id=str(interaction.guild_id),
                database_path=get_database_path(),
            )
            matches = [
                item for item in records
                if item["enabled"]
                and str(item["channel_id"]) == str(interaction.channel_id)
                and str(item["server_identifier"]) == server_identifier
            ]
            if not matches:
                await interaction.response.send_message(
                    "You don't have an active status post for that server in this channel.",
                    ephemeral=True,
                )
                return
            stopped = 0
            for item in matches:
                changed = await asyncio.to_thread(
                    disable_discord_server_status_subscription,
                    subscription_id=int(item["subscription_id"]),
                    discord_user_id=discord_id,
                    guild_id=str(interaction.guild_id),
                    database_path=get_database_path(),
                )
                if changed:
                    stopped += 1
                    try:
                        if item["message_id"] is not None:
                            post = await interaction.channel.fetch_message(int(item["message_id"]))
                            await post.edit(
                                content="**Cymru Hosting server status**\nTracking stopped by the linked customer. This message will no longer be updated.",
                                allowed_mentions=discord.AllowedMentions.none(),
                            )
                    except Exception as exc:
                        logger.info(
                            "Stopped Discord status post could not be edited (%s).",
                            type(exc).__name__,
                            extra={"event_code": "discord.status_post_stop_edit_failed"},
                        )
            await interaction.response.send_message(
                "Status tracking stopped. The existing message will not be updated again.",
                ephemeral=True,
            )

        @self.tree.command(name="unlink", description="Unlink one of your Cymru Hosting Game Panel accounts")
        @app_commands.dm_only()
        @app_commands.describe(username="Panel username to unlink; omit only when you have one account")
        async def unlink(interaction: discord.Interaction, username: str | None = None) -> None:
            if not self.dm_support_enabled:
                await interaction.response.send_message("Discord DM support is currently disabled.", ephemeral=True)
                return
            discord_id = str(interaction.user.id)
            records = await asyncio.to_thread(list_discord_panel_accounts, discord_id, database_path=get_database_path())
            if not records:
                await interaction.response.send_message("You have no linked Cymru Hosting Game Panel accounts.", ephemeral=True)
                return
            if username is None and len(records) > 1:
                await interaction.response.send_message("You have multiple accounts. Use /unlink and specify the exact Panel username.", ephemeral=True)
                return
            target_name = username.strip().lower() if username else str(records[0]["panel_username"]).lower()
            matches = [item for item in records if item["panel_username"].lower() == target_name]
            if len(matches) != 1:
                await interaction.response.send_message("I couldn't find one matching linked account. Use /accounts.", ephemeral=True)
                return
            target = matches[0]
            await asyncio.to_thread(
                unlink_discord_panel_account,
                discord_id,
                str(target["panel_account_id"]),
                database_path=get_database_path(),
            )
            remaining = await asyncio.to_thread(
                list_discord_panel_accounts, discord_id, database_path=get_database_path()
            )
            await interaction.response.send_message(
                f"{target['panel_username']} has been unlinked. "
                + (f"{len(remaining)} account(s) remain linked." if remaining else "No Panel accounts remain linked."),
                ephemeral=True,
            )

        @self.tree.command(name="approve_action", description="Confirm a pending server start, stop or restart")
        @app_commands.dm_only()
        @app_commands.describe(approval_id="The confirmation reference Orinoco sent you")
        async def approve_action(interaction: discord.Interaction, approval_id: str) -> None:
            if not self.dm_support_enabled or not bool(get_runtime_setting("hosting.customer_power_actions_enabled")):
                await interaction.response.send_message("Customer server actions are currently disabled by the administrator.", ephemeral=True)
                return
            linked_user_id = await asyncio.to_thread(get_discord_panel_customer_user_id, str(interaction.user.id), database_path=get_database_path())
            if linked_user_id is None:
                await interaction.response.send_message("Link your Cymru Hosting Game Panel account with /link before confirming a server action.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                result = await approve_and_execute_power_action(
                    approval_id=approval_id, user_id=linked_user_id,
                    discord_user_id=str(interaction.user.id), database_path=get_database_path(),
                )
                reply = f"{result['message']} Action reference: {result['action_ref']}."
            except PowerActionError as error:
                reply = str(error)
            except Exception as exc:
                logger.warning("Discord action confirmation failed (%s).", type(exc).__name__)
                reply = "I couldn't safely confirm the final result. Check your Panel before retrying."
            await interaction.followup.send(reply, ephemeral=True)

        @self.tree.command(name="reject_action", description="Cancel a pending server action")
        @app_commands.dm_only()
        @app_commands.describe(approval_id="The confirmation reference Orinoco sent you")
        async def reject_action(interaction: discord.Interaction, approval_id: str) -> None:
            linked_user_id = await asyncio.to_thread(get_discord_panel_customer_user_id, str(interaction.user.id), database_path=get_database_path())
            if linked_user_id is None:
                await interaction.response.send_message("Link your Cymru Hosting Game Panel account with /link before managing a server action.", ephemeral=True)
                return
            try:
                result = await asyncio.to_thread(
                    reject_power_action_request, approval_id=approval_id,
                    user_id=linked_user_id, discord_user_id=str(interaction.user.id),
                    database_path=get_database_path(),
                )
                reply = f"{result['message']} Action reference: {result['action_ref']}."
            except PowerActionError as error:
                reply = str(error)
            except Exception as exc:
                logger.warning("Discord action cancellation failed (%s).", type(exc).__name__)
                reply = "I couldn't confirm the cancellation. Please check your server action history."
            await interaction.response.send_message(reply, ephemeral=True)

        @self.tree.command(name="status", description="Check your Cymru Hosting Game Panel account links")
        @app_commands.dm_only()
        async def status(interaction: discord.Interaction) -> None:
            if not self.dm_support_enabled:
                await interaction.response.send_message("Discord DM support is currently disabled.", ephemeral=True)
                return
            records = await asyncio.to_thread(list_discord_panel_accounts, str(interaction.user.id), database_path=get_database_path())
            if records:
                active_name = next((str(item["panel_username"]) for item in records if item["is_default"]), str(records[0]["panel_username"]))
                reply = f"You have {len(records)} Game Panel account(s) linked. Active account: {active_name}."
            else:
                reply = "No Cymru Hosting Game Panel account is linked. Use /link in this DM to connect one."
            await interaction.response.send_message(reply, ephemeral=True)

    async def _heartbeat_loop(self) -> None:
        """Report gateway and queue-worker health without message content."""
        while True:
            try:
                write_heartbeat("discord", "pass" if self.is_ready() else "warning")
                queue_task = self.worker_task
                queue_running = queue_task is not None and not queue_task.done()
                progress = self.queue_state.snapshot()
                queue_status = discord_queue_status(
                    queue_running,
                    progress["queue_depth"],
                    self.queue.maxsize,
                    progress["oldest_wait_seconds"],
                    progress["processing_seconds"],
                )
                write_heartbeat(
                    "discord_queue", queue_status,
                    details=progress,
                )
            except OSError as exc:
                logger.info("Discord heartbeat write failed (%s).", type(exc).__name__)
            await asyncio.sleep(20)

    async def on_disconnect(self) -> None:
        try:
            write_heartbeat("discord", "warning")
        except OSError:
            pass

    async def on_resumed(self) -> None:
        try:
            write_heartbeat("discord", "pass")
        except OSError:
            pass

    async def on_ready(self) -> None:
        try:
            write_heartbeat("discord", "pass")
        except OSError:
            pass
        if self.user is not None:
            logger.info(
                "Discord text worker connected as bot ID %s; message-content intent requested=%s.",
                self.user.id,
                self.message_content_intent,
            )

    def _mark_seen(self, message_id: str) -> bool:
        if message_id in self.seen_messages:
            return False
        self.seen_messages[message_id] = None
        if len(self.seen_messages) > MAX_SEEN_MESSAGES:
            self.seen_messages.popitem(last=False)
        return True

    def _should_notify_unlinked(self, user_id: str) -> bool:
        now = asyncio.get_running_loop().time()
        previous = self.unlinked_notices.get(user_id)
        if previous is not None and now - previous < 600:
            return False
        self.unlinked_notices[user_id] = now
        if len(self.unlinked_notices) > MAX_UNLINKED_NOTICES:
            self.unlinked_notices.popitem(last=False)
        return True

    async def _send_ack(
        self, message: discord.Message, text: str, *, view: discord.ui.View | None = None
    ) -> discord.Message | None:
        """Send a user-visible acknowledgement without risking duplicate work."""
        try:
            return await message.reply(
                text,
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
                view=view,
            )
        except Exception as exc:
            logger.info("Discord acknowledgement delivery failed (%s).", type(exc).__name__)
            return None

    async def _message_is_authorised(self, message: discord.Message) -> bool:
        """Recheck DM enablement or the current guild policy before an acknowledgement."""
        if (
            self.user is None
            or message.author.bot
            or message.webhook_id is not None
            or not discord_integration_enabled()
        ):
            return False
        if message.guild is None:
            return self.dm_support_enabled
        policy = await asyncio.to_thread(
            get_discord_channel_policy,
            str(message.guild.id),
            str(message.channel.id),
            database_path=get_database_path(),
        )
        if not channel_policy_allows_message(
            policy, bot_mentioned=self.user in message.mentions
        ):
            return False
        return True

    async def _delayed_ack(self, message: discord.Message, *, queued: bool = False) -> None:
        """Send bounded processing and reassurance notices only while work remains active."""
        try:
            if not queued:
                await asyncio.sleep(self.ack_settings.delay_seconds)
                if not await self._message_is_authorised(message):
                    return
                await self._send_ack(message, self.ack_settings.processing_message)
            if not self.ack_settings.reassurance_enabled:
                return
            await asyncio.sleep(self.ack_settings.reassurance_delay_seconds)
            if not await self._message_is_authorised(message):
                return
            language = detect_message_language(message.content)
            reassurance = (
                self.ack_settings.reassurance_message_cy
                if language == "cy"
                else self.ack_settings.reassurance_message_en
            )
            await self._send_ack(message, reassurance)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.info("Discord acknowledgement check failed (%s).", type(exc).__name__)

    async def _cancel_ack(self, message: discord.Message) -> None:
        task = self.ack_tasks.pop(str(message.id), None)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _send_failure_notice(self, message: discord.Message) -> None:
        """Send an error notice only while the original user/channel is still authorised."""
        if await self._message_is_authorised(message):
            await self._send_ack(message, self.ack_settings.error_message)

    async def on_message(self, message: discord.Message) -> None:
        is_dm = message.guild is None
        if (
            self.user is None
            or (is_dm and not self.dm_support_enabled)
            or message.author.bot
            or message.webhook_id is not None
            or not self._mark_seen(str(message.id))
        ):
            return
        if is_dm and message.attachments and await self._message_is_authorised(message):
            if await handle_pending_support_upload(message):
                return
        policy = None
        if not is_dm:
            policy = await asyncio.to_thread(
                get_discord_channel_policy,
                str(message.guild.id),
                str(message.channel.id),
                database_path=get_database_path(),
            )
        content = message.content
        mentioned = self.user in message.mentions
        if not should_handle_message(
            guild_id=str(message.guild.id) if message.guild else None,
            author_is_bot=bool(message.author.bot),
            webhook_id=str(message.webhook_id) if message.webhook_id else None,
            policy=policy,
            bot_mentioned=mentioned,
            content=content,
            is_dm=is_dm,
        ):
            return
        if len(content) > MAX_MESSAGE_CHARS:
            if mentioned or is_dm:
                await message.reply(
                    "Please keep Discord messages under 1,800 characters.",
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            return
        if not self.rate_limiter.allow(str(message.author.id), str(message.channel.id)):
            if mentioned or is_dm:
                await message.reply(
                    "Orinoco is receiving messages too quickly. Please wait a little before trying again.",
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            return
        request_content = re.sub(rf"<@!?{self.user.id}>", "", content).strip()

        # Resolve deterministic, low-cost requests before touching the AI queue.
        # Recheck current channel/DM authorisation immediately before replying.
        if is_orinoco_runtime_status_request(request_content):
            if await self._message_is_authorised(message):
                await self._send_ack(message, format_orinoco_runtime_status())
            return

        quick_reply = quick_reply_for_message(request_content)
        if quick_reply is not None:
            if await self._message_is_authorised(message):
                await self._send_ack(message, quick_reply)
            return

        linked_user_id = await asyncio.to_thread(
            get_discord_panel_customer_user_id,
            str(message.author.id),
            database_path=get_database_path(),
        )
        private_hosting_request = (
            requires_linked_hosting_account(request_content)
            and not _is_manual_public_minecraft_request(request_content)
        )
        if linked_user_id is None and private_hosting_request:
            if self._should_notify_unlinked(str(message.author.id)):
                await message.reply(
                    "I can answer general questions without linking. To check or help with a server hosted by us, first link your Cymru Hosting Game Panel account using /link in a direct message with me.",
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            return
        if not self.queue.full():
            # Reserve synchronously before yielding so the next event is correctly queued.
            queued_behind_work = self.queue_state.reserve()
            acknowledgement_ready = asyncio.Event()
            try:
                self.queue.put_nowait((message, acknowledgement_ready))
            except asyncio.QueueFull:
                self.queue_state.complete()
                if mentioned or is_dm:
                    await message.reply(
                        "Orinoco is busy with other requests. Please try again shortly.",
                        mention_author=False,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                return
            try:
                if queued_behind_work:
                    if await self._message_is_authorised(message):
                        await self._send_ack(message, self.ack_settings.queued_message)
                self.ack_tasks[str(message.id)] = asyncio.create_task(
                    self._delayed_ack(message, queued=queued_behind_work),
                    name=f"orinoco-discord-ack-{message.id}",
                )
            finally:
                acknowledgement_ready.set()
        elif mentioned or is_dm:
            await message.reply(
                "Orinoco is busy with other requests. Please try again shortly.",
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )

    async def _queue_worker(self) -> None:
        while True:
            message, acknowledgement_ready = await self.queue.get()
            try:
                await acknowledgement_ready.wait()
                self.queue_state.start()
                try:
                    await self._process_message(message)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if isinstance(exc, OllamaError):
                        safe_code = exc.error_code if re.fullmatch(r"[a-z0-9_]{1,48}", exc.error_code) else "inference_failed"
                        safe_stage = exc.stage if re.fullmatch(r"[a-z0-9_]{1,48}", exc.stage) else "unknown"
                        logger.warning(
                            "Discord message processing failed (error_code=%s stage=%s).",
                            safe_code,
                            safe_stage,
                            extra={
                                "event_code": "discord.message_processing_failed",
                                "error_code": safe_code,
                                "failure_stage": safe_stage,
                            },
                        )
                    else:
                        logger.warning(
                            "Discord message processing failed (%s).",
                            type(exc).__name__,
                            extra={
                                "event_code": "discord.message_processing_failed",
                                "exception_type": type(exc).__name__,
                            },
                        )
                    try:
                        await self._send_failure_notice(message)
                    except Exception as notice_exc:
                        logger.info(
                            "Discord failure notice delivery failed (%s).",
                            type(notice_exc).__name__,
                        )
            finally:
                await self._cancel_ack(message)
                self.queue_state.complete()
                self.queue.task_done()

    async def _send_private_hosting_reply(
        self, message: discord.Message, answer: str
    ) -> None:
        """Deliver account-specific Panel data by DM, never into a shared guild channel."""
        try:
            for chunk in split_discord_message(answer):
                await message.author.send(
                    chunk,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
        except Exception as exc:
            # Never fall back to posting account-specific data in the guild channel.
            logger.info(
                "Private Discord hosting reply delivery failed (%s).",
                type(exc).__name__,
            )
            await message.reply(
                "I couldn't send you a private reply. Please enable direct messages "
                "from this server or use your private Orinoco web chat. I won't post "
                "account details in this channel.",
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        await message.reply(
            "I've sent you a private reply.",
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def _process_message(self, message: discord.Message) -> None:
        is_dm = message.guild is None
        if (
            not discord_integration_enabled()
            or (is_dm and not self.dm_support_enabled)
            or self.user is None
        ):
            return
        guild_scope = str(message.guild.id) if message.guild is not None else str(message.channel.id)
        policy = None
        if not is_dm:
            policy = await asyncio.to_thread(
                get_discord_channel_policy,
                guild_scope,
                str(message.channel.id),
                database_path=get_database_path(),
            )
            if not channel_policy_allows_message(
                policy, bot_mentioned=self.user in message.mentions
            ):
                return

        linked_user_id = await asyncio.to_thread(
            get_discord_panel_customer_user_id,
            str(message.author.id),
            database_path=get_database_path(),
        )

        content = re.sub(rf"<@!?{self.user.id}>", "", message.content).strip()
        if not content or len(content) > MAX_MESSAGE_CHARS:
            return
        runtime_status_request = is_orinoco_runtime_status_request(content)
        private_hosting_request = (
            requires_linked_hosting_account(content)
            and not _is_manual_public_minecraft_request(content)
            and not runtime_status_request
        )
        if runtime_status_request:
            await self._send_ack(message, format_orinoco_runtime_status())
            return
        if linked_user_id is None and private_hosting_request:
            if self._should_notify_unlinked(str(message.author.id)):
                await self._send_ack(
                    message,
                    "I can answer general questions without linking. To check or help with a server hosted by us, first link your Cymru Hosting Game Panel account using /link in a direct message with me.",
                )
            return

        power_signal = parse_power_action_request(content)
        if power_signal is None and is_power_action_candidate(content):
            if not is_dm:
                await self._send_ack(
                    message,
                    "For your privacy, server start, stop and restart requests must be sent to me in a direct message.",
                )
                return
            if linked_user_id is None:
                await self._send_ack(
                    message,
                    "Link your Cymru Hosting Game Panel account first with /link in this DM. I need your linked Game Panel connection before I can help with a server action.",
                )
                return
            await self._send_ack(
                message,
                "I can only request start, stop or restart when I can identify the exact server. Please say, for example, 'restart my server called Survival'. I cannot change server settings, files or plugins.",
            )
            return

        if power_signal is not None:
            if not is_dm:
                await self._send_ack(
                    message,
                    "For your privacy, server start, stop and restart requests must be sent to me in a direct message.",
                )
                return
            if linked_user_id is None:
                await self._send_ack(
                    message,
                    "Link your Cymru Hosting Game Panel account first with /link in this DM. I need your linked Game Panel connection before I can request a server action.",
                )
                return
            try:
                result = await create_power_action_request(
                    user_id=linked_user_id,
                    discord_user_id=str(message.author.id),
                    message=content,
                    database_path=get_database_path(),
                )
            except PowerActionError as error:
                await self._send_ack(message, str(error))
                return
            except Exception as exc:
                logger.warning("Discord action request failed (%s).", type(exc).__name__)
                await self._send_ack(
                    message,
                    "I couldn't safely prepare a confirmation request. No server change was made. Please try again or contact Cymru Hosting.",
                )
                return
            if result["status"] == "awaiting_confirmation":
                approval_id = str(result["approval_id"])
                requester_discord_id = str(message.author.id)

                class PowerActionApprovalView(discord.ui.View):
                    def __init__(self) -> None:
                        super().__init__(timeout=300)
                        self.message: discord.Message | None = None

                    async def _finish(self, interaction: discord.Interaction) -> None:
                        for item in self.children:
                            item.disabled = True
                        if interaction.message is not None:
                            try:
                                await interaction.message.edit(view=self)
                            except discord.HTTPException:
                                logger.info("Could not disable completed power-action buttons.")

                    @discord.ui.button(label="Approve", style=discord.ButtonStyle.success)
                    async def approve_button(
                        self, interaction: discord.Interaction, button: discord.ui.Button
                    ) -> None:
                        if str(interaction.user.id) != requester_discord_id:
                            await interaction.response.send_message(
                                "Only the person who requested this server action can approve it.",
                                ephemeral=True,
                            )
                            return
                        await interaction.response.defer(ephemeral=True, thinking=True)
                        try:
                            linked_id = await asyncio.to_thread(
                                get_discord_panel_customer_user_id,
                                requester_discord_id,
                                database_path=get_database_path(),
                            )
                            if linked_id is None:
                                raise PowerActionError("Your linked Cymru Hosting Game Panel account is no longer available.")
                            outcome = await approve_and_execute_power_action(
                                approval_id=approval_id,
                                user_id=linked_id,
                                discord_user_id=requester_discord_id,
                                database_path=get_database_path(),
                            )
                            response_text = (
                                f"{outcome['message']} Action reference: {outcome['action_ref']}."
                            )
                        except PowerActionError as error:
                            response_text = str(error)
                        except Exception as exc:
                            logger.warning("Discord button approval failed (%s).", type(exc).__name__)
                            response_text = "I couldn't safely confirm the result. Please check your Panel before retrying."
                        await self._finish(interaction)
                        await interaction.followup.send(response_text, ephemeral=True)

                    @discord.ui.button(label="Reject", style=discord.ButtonStyle.danger)
                    async def reject_button(
                        self, interaction: discord.Interaction, button: discord.ui.Button
                    ) -> None:
                        if str(interaction.user.id) != requester_discord_id:
                            await interaction.response.send_message(
                                "Only the person who requested this server action can reject it.",
                                ephemeral=True,
                            )
                            return
                        await interaction.response.defer(ephemeral=True, thinking=True)
                        try:
                            linked_id = await asyncio.to_thread(
                                get_discord_panel_customer_user_id,
                                requester_discord_id,
                                database_path=get_database_path(),
                            )
                            if linked_id is None:
                                raise PowerActionError("Your linked Cymru Hosting Game Panel account is no longer available.")
                            outcome = await asyncio.to_thread(
                                reject_power_action_request,
                                approval_id=approval_id,
                                user_id=linked_id,
                                discord_user_id=requester_discord_id,
                                database_path=get_database_path(),
                            )
                            response_text = (
                                f"{outcome['message']} Action reference: {outcome['action_ref']}."
                            )
                        except PowerActionError as error:
                            response_text = str(error)
                        except Exception as exc:
                            logger.warning("Discord button rejection failed (%s).", type(exc).__name__)
                            response_text = "I couldn't confirm the cancellation. Please check your action history."
                        await self._finish(interaction)
                        await interaction.followup.send(response_text, ephemeral=True)

                    async def on_timeout(self) -> None:
                        for item in self.children:
                            item.disabled = True
                        if self.message is not None:
                            try:
                                await self.message.edit(view=self)
                            except discord.HTTPException:
                                logger.info("Could not disable expired power-action buttons.")

                view = PowerActionApprovalView()
                reply = (
                    f"**Confirm {result['signal']} for {result['server_name']}?** "
                    "This may interrupt players. Orinoco has not changed the server. "
                    "Choose Approve or Reject below. This request expires in five minutes. "
                    f"Reference: {result['action_ref']}."
                )
                view.message = await self._send_ack(message, reply, view=view)
            else:
                reply = f"{result['message']} Action reference: {result['action_ref']}."
                await self._send_ack(message, reply)
            return

        chat_user_id = linked_user_id
        if chat_user_id is None:
            chat_user_id = await asyncio.to_thread(
                get_or_create_discord_guest_user_id,
                str(message.author.id),
                database_path=get_database_path(),
            )
            conversation_id = await asyncio.to_thread(
                get_discord_guest_conversation_id,
                str(message.author.id),
                guild_scope,
                str(message.channel.id),
                chat_user_id,
                database_path=get_database_path(),
            )
        else:
            conversation_id = await asyncio.to_thread(
                get_discord_guest_conversation_id,
                str(message.author.id),
                guild_scope,
                str(message.channel.id),
                chat_user_id,
                database_path=get_database_path(),
            )

        # Public one-off Minecraft status checks are general questions and do
        # not require a linked hosting account. The helper accepts only an
        # Orinoco guest/account identity and a validated public target.
        manual_minecraft_reference = await build_manual_minecraft_reference(
            message=content,
            authenticated_user_id=chat_user_id,
        )
        hosting_reference = (
            None if linked_user_id is None or manual_minecraft_reference is not None
            else await build_hosting_reference_section(
                user_id=chat_user_id,
                message=content,
                database_path=get_database_path(),
            )
        )
        if (
            private_hosting_request
            or hosting_reference is not None
            or manual_minecraft_reference is not None
        ):
            # Keep live status and customer-specific references out of reusable chat history.
            conversation_id = None

        # Recheck account linking and channel policy after the Panel round-trip,
        # before any fetched customer data is passed to local inference.
        current_user = await asyncio.to_thread(
            get_discord_panel_customer_user_id,
            str(message.author.id),
            database_path=get_database_path(),
        )
        current_policy = None
        if not is_dm:
            current_policy = await asyncio.to_thread(
                get_discord_channel_policy,
                guild_scope,
                str(message.channel.id),
                database_path=get_database_path(),
            )
        if current_user != linked_user_id or (
            not is_dm and not channel_policy_allows_message(
                current_policy, bot_mentioned=self.user in message.mentions
            )
        ) or (is_dm and not self.dm_support_enabled):
            return

        # A live network result is factual operational data. Return the verified
        # result directly; never ask a probabilistic model to invent, alter or
        # disclaim a ping that has already been performed.
        if manual_minecraft_reference is not None:
            await self._send_ack(
                message,
                format_manual_minecraft_reply(manual_minecraft_reference, content),
            )
            return

        broad_game_reply = format_broad_game_availability_reply(content)
        if broad_game_reply is not None:
            await self._send_ack(message, broad_game_reply)
            return

        game_availability_reference = await build_game_availability_reference_with_panel(
            content, database_path=get_database_path()
        )
        game_version_reference, game_version_guidance = (
            await build_discord_game_version_context(
                content, database_path=get_database_path()
            )
        )

        turn = await run_chat_turn(
            user_id=chat_user_id,
            message=content,
            conversation_id=conversation_id,
            web_search=False,
            database_path=get_database_path(),
            additional_reference_sections=[
                section for section in (
                    manual_minecraft_reference, hosting_reference, game_availability_reference, game_version_reference
                )
                if section is not None
            ] or None,
            additional_system_guidance=(
                format_capability_guidance()
                + "\n"
                + (HOSTING_CHAT_GUIDANCE if hosting_reference is not None else "")
                + ("\n" + game_version_guidance if game_version_guidance else "")
                + (
                    "\nFor this turn, a manual Minecraft status result may be attached. "
                    "Report its exact outcome. A timeout or unreachable endpoint is not "
                    "proof that the server is offline."
                    if manual_minecraft_reference is not None else ""
                )
                or None
            ),
            # Live hosting/status data is transient reference data, not personal memory.
            allow_auto_save_memories=(
                linked_user_id is not None
                and not private_hosting_request
                and hosting_reference is None
                and manual_minecraft_reference is None
                and game_version_guidance is None
            ),
            # Private Panel data and one-off live status are reply-only; do not
            # create an unlinked orphan conversation or retain customer details.
            persist_exchange=not (
                private_hosting_request
                or hosting_reference is not None
                or manual_minecraft_reference is not None
            ),
        )
        if (
            conversation_id is None
            and not private_hosting_request
            and hosting_reference is None
            and manual_minecraft_reference is None
        ):
            if linked_user_id is None:
                mapped = await asyncio.to_thread(
                    set_discord_guest_conversation_id,
                    str(message.author.id),
                    guild_scope,
                    str(message.channel.id),
                    turn.conversation_id,
                    chat_user_id,
                    database_path=get_database_path(),
                )
            else:
                mapped = await asyncio.to_thread(
                    set_discord_guest_conversation_id,
                    str(message.author.id),
                    guild_scope,
                    str(message.channel.id),
                    turn.conversation_id,
                    chat_user_id,
                    database_path=get_database_path(),
                )
            if not mapped:
                return

        # Recheck link and channel policy before emitting a reply: unlink/disable
        # revokes access immediately, even if inference was already queued.
        current_user = await asyncio.to_thread(
            get_discord_panel_customer_user_id,
            str(message.author.id),
            database_path=get_database_path(),
        )
        current_policy = None
        if not is_dm:
            current_policy = await asyncio.to_thread(
                get_discord_channel_policy,
                guild_scope,
                str(message.channel.id),
                database_path=get_database_path(),
            )
        if current_user != linked_user_id or (
            not is_dm and not channel_policy_allows_message(
                current_policy, bot_mentioned=self.user in message.mentions
            )
        ) or (is_dm and not self.dm_support_enabled):
            return

        if private_hosting_request or hosting_reference is not None:
            if not is_dm:
                # Guild channels may be visible to other customers. Keep every
                # personal hosted-server answer private, even if no Panel data was
                # available for this turn.
                await self._send_private_hosting_reply(message, turn.answer)
                return
            # In a DM, the current conversation is already private; continue
            # through the ordinary reply path below.

        reply_text = format_research_sources(turn.answer, turn.web_sources, turn.business_sources)
        chunks = split_discord_message(reply_text)
        for index, chunk in enumerate(chunks):
            if index == 0:
                await message.reply(
                    chunk,
                    mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                await message.channel.send(
                    chunk,
                    allowed_mentions=discord.AllowedMentions.none(),
                )


async def run() -> None:
    """Start the optional Discord gateway client without exposing its token."""
    if not discord_integration_enabled():
        logger.info("Discord integration is disabled; worker will exit.")
        return
    try:
        token = get_discord_bot_token()
    except RuntimeError:
        logger.exception("Discord credential could not be decrypted; worker will not start.")
        return
    if not token:
        logger.error("Discord is enabled but no bot token is configured.")
        return
    client = OrinocoDiscordClient()
    try:
        await client.start(token)
    except discord.LoginFailure:
        logger.error("Discord authentication failed; check the hidden DISCORD_TOKEN setting.")
    except discord.PrivilegedIntentsRequired:
        logger.error("Discord requires Message Content Intent for enabled DM support or a natural-participation channel. Enable it in the Developer Portal or disable DM support / use mention-only channels, then restart Orinoco.")
    finally:
        if client.heartbeat_task is not None:
            client.heartbeat_task.cancel()
            await asyncio.gather(client.heartbeat_task, return_exceptions=True)
        await client.close()


def main() -> None:
    """Worker process entry point."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(run())


if __name__ == "__main__":
    main()
