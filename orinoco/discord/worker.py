"""Optional Discord text worker. Imported only inside its isolated venv."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections import OrderedDict
from typing import Any

import discord
from discord import app_commands

from orinoco.research.presentation import format_research_sources
from orinoco.actions.capabilities import format_capability_guidance
from orinoco.chat.turn import run_chat_turn
from orinoco.llm.ollama import OllamaError
from orinoco.hosting.context import (
    HOSTING_CHAT_GUIDANCE,
    build_hosting_reference_section,
    requires_linked_hosting_account,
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
from orinoco.db import (
    consume_discord_link_code,
    delete_discord_channel_policy,
    get_database_path,
    get_discord_channel_policy,
    get_discord_conversation_id,
    get_discord_linked_user_id,
    get_or_create_discord_guest_user_id,
    get_discord_guest_conversation_id,
    set_discord_guest_conversation_id,
    list_discord_channel_policies,
    set_discord_conversation_id,
    unlink_discord_account,
)
from orinoco.discord.ack import DiscordAckSettings, DiscordAckQueueState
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
        )
        self.queue_state = DiscordAckQueueState()
        self.ack_tasks: dict[str, asyncio.Task[None]] = {}
        self.heartbeat_task: asyncio.Task[None] | None = None

    async def setup_hook(self) -> None:
        self.worker_task = asyncio.create_task(self._queue_worker(), name="orinoco-discord-queue")
        self.heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(), name="orinoco-discord-heartbeat"
        )
        self._register_commands()
        await self.tree.sync()

    async def close(self) -> None:
        """Stop Orinoco-owned background tasks before closing the Discord gateway."""
        background_tasks: list[asyncio.Task[Any]] = []
        if self.heartbeat_task is not None:
            background_tasks.append(self.heartbeat_task)
            self.heartbeat_task = None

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

    def _register_commands(self) -> None:
        @self.tree.command(name="link", description="Link your existing Orinoco account")
        @app_commands.dm_only()
        async def link(interaction: discord.Interaction, code: str) -> None:
            """Consume a short-lived Orinoco linking code in a private bot DM."""
            if not discord_integration_enabled():
                await interaction.response.send_message(
                    "Discord integration is not enabled in Orinoco.",
                    ephemeral=True,
                )
                return
            code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
            try:
                await asyncio.to_thread(
                    consume_discord_link_code,
                    code_hash,
                    str(interaction.user.id),
                    database_path=get_database_path(),
                )
            except Exception as exc:
                # Do not log the supplied code or exception text.
                logger.info("Discord account-link attempt rejected (%s).", type(exc).__name__)
                await interaction.response.send_message(
                    "That linking code is invalid, expired or already used. Generate a new one in Orinoco.",
                    ephemeral=True,
                )
                return
            await interaction.response.send_message(
                "Your Discord account is now linked to Orinoco.",
                ephemeral=True,
            )

        @self.tree.command(name="unlink", description="Disconnect your Discord account from Orinoco")
        @app_commands.dm_only()
        async def unlink(interaction: discord.Interaction) -> None:
            """Revoke only the invoking Discord identity's account link."""
            linked_user_id = await asyncio.to_thread(
                get_discord_linked_user_id,
                str(interaction.user.id),
                database_path=get_database_path(),
            )
            if linked_user_id is None:
                await interaction.response.send_message(
                    "No Orinoco account is linked to this Discord identity.",
                    ephemeral=True,
                )
                return
            await asyncio.to_thread(
                unlink_discord_account,
                linked_user_id,
                database_path=get_database_path(),
            )
            await interaction.response.send_message(
                "Your Discord account has been unlinked. Your Orinoco conversations and memories remain in your Orinoco account.",
                ephemeral=True,
            )

        @self.tree.command(name="approve_action", description="Confirm a pending server start, stop or restart")
        @app_commands.dm_only()
        @app_commands.describe(approval_id="The 32-character confirmation reference Orinoco sent you")
        async def approve_action(interaction: discord.Interaction, approval_id: str) -> None:
            """Approve and execute only the exact customer-owned action in the saved request."""
            if not self.dm_support_enabled or not bool(
                get_runtime_setting("hosting.customer_power_actions_enabled")
            ):
                await interaction.response.send_message(
                    "Customer server actions are currently disabled by the administrator.",
                    ephemeral=True,
                )
                return
            linked_user_id = await asyncio.to_thread(
                get_discord_linked_user_id,
                str(interaction.user.id),
                database_path=get_database_path(),
            )
            if linked_user_id is None:
                await interaction.response.send_message(
                    "Link your Orinoco account before confirming a server action.",
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                result = await approve_and_execute_power_action(
                    approval_id=approval_id,
                    user_id=linked_user_id,
                    discord_user_id=str(interaction.user.id),
                    database_path=get_database_path(),
                )
                reply = f"{result['message']} Action reference: {result['action_ref']}."
            except PowerActionError as error:
                reply = str(error)
            except Exception as exc:
                logger.warning("Discord action confirmation failed (%s).", type(exc).__name__)
                reply = (
                    "I couldn't safely confirm the final result. Check your Panel and "
                    "My server actions history before retrying."
                )
            await interaction.followup.send(reply, ephemeral=True)

        @self.tree.command(name="reject_action", description="Cancel a pending server action")
        @app_commands.dm_only()
        @app_commands.describe(approval_id="The 32-character confirmation reference Orinoco sent you")
        async def reject_action(interaction: discord.Interaction, approval_id: str) -> None:
            """Reject one pending action for the invoking linked customer only."""
            linked_user_id = await asyncio.to_thread(
                get_discord_linked_user_id,
                str(interaction.user.id),
                database_path=get_database_path(),
            )
            if linked_user_id is None:
                await interaction.response.send_message(
                    "Link your Orinoco account before managing a server action.",
                    ephemeral=True,
                )
                return
            try:
                result = await asyncio.to_thread(
                    reject_power_action_request,
                    approval_id=approval_id,
                    user_id=linked_user_id,
                    discord_user_id=str(interaction.user.id),
                    database_path=get_database_path(),
                )
                reply = f"{result['message']} Action reference: {result['action_ref']}."
            except PowerActionError as error:
                reply = str(error)
            except Exception as exc:
                logger.warning("Discord action cancellation failed (%s).", type(exc).__name__)
                reply = "I couldn't confirm the cancellation. Please check My server actions history."
            await interaction.response.send_message(reply, ephemeral=True)

        @self.tree.command(name="status", description="Check your Orinoco account link")
        @app_commands.dm_only()
        async def status(interaction: discord.Interaction) -> None:
            linked = await asyncio.to_thread(
                get_discord_linked_user_id,
                str(interaction.user.id),
                database_path=get_database_path(),
            )
            await interaction.response.send_message(
                "Your Discord identity is linked to Orinoco."
                if linked is not None
                else "No Orinoco account is linked to this Discord identity.",
                ephemeral=True,
            )

    async def _heartbeat_loop(self) -> None:
        """Report gateway and queue-worker health without message content."""
        while True:
            try:
                write_heartbeat("discord", "pass" if self.is_ready() else "warning")
                queue_task = self.worker_task
                queue_running = queue_task is not None and not queue_task.done()
                queue_status = discord_queue_status(
                    queue_running,
                    self.queue.qsize(),
                    self.queue.maxsize,
                )
                write_heartbeat("discord_queue", queue_status)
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

    async def _send_ack(self, message: discord.Message, text: str) -> None:
        """Send a user-visible acknowledgement without risking duplicate work."""
        try:
            await message.reply(
                text,
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception as exc:
            logger.info("Discord acknowledgement delivery failed (%s).", type(exc).__name__)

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

    async def _delayed_ack(self, message: discord.Message) -> None:
        """Acknowledge only if generation takes longer than the configured grace period."""
        try:
            await asyncio.sleep(self.ack_settings.delay_seconds)
            if await self._message_is_authorised(message):
                await self._send_ack(message, self.ack_settings.processing_message)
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
        linked_user_id = await asyncio.to_thread(
            get_discord_linked_user_id,
            str(message.author.id),
            database_path=get_database_path(),
        )
        request_content = re.sub(rf"<@!?{self.user.id}>", "", content).strip()
        private_hosting_request = (
            requires_linked_hosting_account(request_content)
            and not _is_manual_public_minecraft_request(request_content)
        )
        if linked_user_id is None and private_hosting_request:
            if self._should_notify_unlinked(str(message.author.id)):
                await message.reply(
                    "I can answer general questions without linking. To check or help with a server hosted by us, first link your Orinoco account using /link in a direct message with me.",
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
                else:
                    self.ack_tasks[str(message.id)] = asyncio.create_task(
                        self._delayed_ack(message),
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
            get_discord_linked_user_id,
            str(message.author.id),
            database_path=get_database_path(),
        )

        content = re.sub(rf"<@!?{self.user.id}>", "", message.content).strip()
        if not content or len(content) > MAX_MESSAGE_CHARS:
            return
        private_hosting_request = (
            requires_linked_hosting_account(content)
            and not _is_manual_public_minecraft_request(content)
        )
        if linked_user_id is None and private_hosting_request:
            if self._should_notify_unlinked(str(message.author.id)):
                await self._send_ack(
                    message,
                    "I can answer general questions without linking. To check or help with a server hosted by us, first link your Orinoco account using /link in a direct message with me.",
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
                    "Link your Orinoco account first with /link in this DM. I need your linked Pterodactyl connection before I can help with a server action.",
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
                    "Link your Orinoco account first with /link in this DM. I need your linked Pterodactyl connection before I can request a server action.",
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
                reply = (
                    f"Action request {result['action_ref']}: {result['signal']} "
                    f"**{result['server_name']}**. This may interrupt players. "
                    f"To proceed, use /approve_action with approval_id "
                    f"`{result['approval_id']}` within five minutes. "
                    "To cancel, use /reject_action with the same approval ID. "
                    "I have not changed the server yet."
                )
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
                get_discord_conversation_id,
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
            get_discord_linked_user_id,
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

        turn = await run_chat_turn(
            user_id=chat_user_id,
            message=content,
            conversation_id=conversation_id,
            web_search=False,
            database_path=get_database_path(),
            additional_reference_sections=[
                section for section in (manual_minecraft_reference, hosting_reference)
                if section is not None
            ] or None,
            additional_system_guidance=(
                format_capability_guidance()
                + "\n"
                + (HOSTING_CHAT_GUIDANCE if hosting_reference is not None else "")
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
                    set_discord_conversation_id,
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
            get_discord_linked_user_id,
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
