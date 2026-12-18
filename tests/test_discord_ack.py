"""Tests for bounded Discord processing acknowledgement configuration."""

import asyncio
from types import SimpleNamespace

import pytest

from orinoco.discord.ack import (
    DEFAULT_ERROR_MESSAGE,
    DEFAULT_PROCESSING_MESSAGE,
    DEFAULT_QUEUED_MESSAGE,
    MAX_ACK_TEXT,
    DiscordAckQueueState,
    get_ack_settings,
)


def test_discord_ack_settings_use_friendly_defaults():
    settings = get_ack_settings({})
    assert settings.delay_seconds == 2.0
    assert settings.processing_message == DEFAULT_PROCESSING_MESSAGE
    assert settings.queued_message == DEFAULT_QUEUED_MESSAGE
    assert settings.error_message == DEFAULT_ERROR_MESSAGE


def test_discord_ack_settings_allow_admin_copy_and_bounded_delay():
    settings = get_ack_settings({
        "ORINOCO_DISCORD_ACK_DELAY_SECONDS": "3.5",
        "ORINOCO_DISCORD_ACK_MESSAGE": "Working on it",
        "ORINOCO_DISCORD_QUEUED_MESSAGE": "Queued",
        "ORINOCO_DISCORD_ERROR_MESSAGE": "Try again",
    })
    assert settings.delay_seconds == 3.5
    assert settings.processing_message == "Working on it"
    assert settings.queued_message == "Queued"
    assert settings.error_message == "Try again"


def test_discord_ack_settings_reject_invalid_delay_and_blank_copy():
    settings = get_ack_settings({
        "ORINOCO_DISCORD_ACK_DELAY_SECONDS": "not-a-number",
        "ORINOCO_DISCORD_ACK_MESSAGE": "   ",
        "ORINOCO_DISCORD_QUEUED_MESSAGE": "",
        "ORINOCO_DISCORD_ERROR_MESSAGE": "",
    })
    assert settings.delay_seconds == 2.0
    assert settings.processing_message == DEFAULT_PROCESSING_MESSAGE
    assert settings.queued_message == DEFAULT_QUEUED_MESSAGE
    assert settings.error_message == DEFAULT_ERROR_MESSAGE


def test_discord_ack_settings_clamp_out_of_range_delay_and_copy_length():
    settings = get_ack_settings({
        "ORINOCO_DISCORD_ACK_DELAY_SECONDS": "20",
        "ORINOCO_DISCORD_ACK_MESSAGE": "x" * (MAX_ACK_TEXT + 100),
    })
    assert settings.delay_seconds == 2.0
    assert len(settings.processing_message) == MAX_ACK_TEXT


def test_queue_state_marks_every_request_after_the_first_as_queued():
    state = DiscordAckQueueState()
    assert state.reserve() is False
    assert state.pending == 1
    assert state.reserve() is True
    assert state.pending == 2
    state.complete()
    assert state.pending == 1
    assert state.reserve() is True
    assert state.pending == 2
    state.complete()
    state.complete()
    assert state.pending == 0
    assert state.reserve() is False


def test_queue_state_tracks_oldest_wait_and_active_processing_duration():
    state = DiscordAckQueueState()
    assert state.reserve(now=10.0) is False
    assert state.reserve(now=12.0) is True
    assert state.snapshot(now=15.0) == {
        "queue_depth": 2,
        "oldest_wait_seconds": 5.0,
        "processing_seconds": 0.0,
    }
    state.start(now=16.0)
    assert state.snapshot(now=21.0) == {
        "queue_depth": 1,
        "oldest_wait_seconds": 9.0,
        "processing_seconds": 5.0,
    }
    state.complete()
    state.start(now=22.0)
    assert state.snapshot(now=25.0)["processing_seconds"] == 3.0
    state.complete()
    assert state.snapshot(now=30.0) == {
        "queue_depth": 0,
        "oldest_wait_seconds": 0.0,
        "processing_seconds": 0.0,
    }


def test_discord_worker_orders_queue_notice_before_processing_and_rechecks_access():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert "await acknowledgement_ready.wait()" in source
    assert "self.queue_state.reserve()" in source
    assert "await self._cancel_ack(message)" in source
    assert "channel_policy_allows_message(" in source
    assert "allowed_mentions=discord.AllowedMentions.none()" in source


def test_discord_worker_reports_processing_failures_without_logging_exception_text():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert "await self._send_failure_notice(message)" in source
    assert '"discord.message_processing_failed"' in source
    assert '"Discord message processing failed (error_code=%s stage=%s)."' in source
    assert "isinstance(exc, OllamaError)" in source
    assert "type(exc).__name__" in source
    assert "str(exc)" not in source


def test_discord_worker_closes_owned_background_tasks_and_accounts_for_queued_items():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert "async def close(self) -> None:" in source
    assert "background_tasks.extend(acknowledgement_tasks)" in source
    assert "background_tasks.append(self.worker_task)" in source
    assert "background_tasks.append(self.status_post_task)" in source
    assert "self.status_post_task = None" in source
    assert "await asyncio.gather(*background_tasks, return_exceptions=True)" in source
    assert "self.queue.get_nowait()" in source
    assert "self.queue.task_done()" in source
    assert "await super().close()" in source


def test_discord_power_actions_are_intercepted_before_model_inference_and_dm_only():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert source.index("power_signal = parse_power_action_request(content)") < source.index(
        "turn = await run_chat_turn("
    )
    assert 'name="approve_action"' in source
    assert 'name="reject_action"' in source
    assert source.count("@app_commands.dm_only()") >= 5
    assert "create_power_action_request(" in source
    assert "approve_and_execute_power_action(" in source
    assert "reject_power_action_request," in source
    assert "For your privacy, server start, stop and restart requests must be sent to me in a direct message." in source


def test_customer_power_action_setting_is_default_off_and_restart_scoped():
    from pathlib import Path

    source = Path("orinoco/admin/settings_catalog.py").read_text(encoding="utf-8")
    assert '"hosting.customer_power_actions_enabled"' in source
    assert '"ORINOCO_HOSTING_POWER_ACTIONS_ENABLED", False' in source


def test_discord_queue_worker_recovers_after_one_message_fails():
    pytest.importorskip("discord")
    from orinoco.discord.worker import OrinocoDiscordClient

    async def scenario():
        queue = asyncio.Queue()
        state = DiscordAckQueueState()
        processed = []
        failed = []
        cancelled_acks = []

        async def process(message):
            processed.append(message)
            if message == "first":
                raise RuntimeError("private exception details")

        async def failure_notice(message):
            failed.append(message)

        async def cancel_ack(message):
            cancelled_acks.append(message)

        harness = SimpleNamespace(
            queue=queue,
            queue_state=state,
            _process_message=process,
            _send_failure_notice=failure_notice,
            _cancel_ack=cancel_ack,
        )
        for message in ("first", "second"):
            state.reserve()
            ready = asyncio.Event()
            ready.set()
            queue.put_nowait((message, ready))

        worker = asyncio.create_task(OrinocoDiscordClient._queue_worker(harness))
        await asyncio.wait_for(queue.join(), timeout=1)
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker

        assert processed == ["first", "second"]
        assert failed == ["first"]
        assert cancelled_acks == ["first", "second"]
        assert state.pending == 0

    asyncio.run(scenario())


def test_discord_queue_worker_cancellation_releases_active_queue_item():
    pytest.importorskip("discord")
    from orinoco.discord.worker import OrinocoDiscordClient

    async def scenario():
        queue = asyncio.Queue()
        state = DiscordAckQueueState()
        processing_started = asyncio.Event()

        async def process(_message):
            processing_started.set()
            await asyncio.Event().wait()

        async def no_op(_message):
            return None

        harness = SimpleNamespace(
            queue=queue,
            queue_state=state,
            _process_message=process,
            _send_failure_notice=no_op,
            _cancel_ack=no_op,
        )
        state.reserve()
        ready = asyncio.Event()
        ready.set()
        queue.put_nowait(("cancel-me", ready))

        worker = asyncio.create_task(OrinocoDiscordClient._queue_worker(harness))
        await asyncio.wait_for(processing_started.wait(), timeout=1)
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker
        await asyncio.wait_for(queue.join(), timeout=1)

        assert state.pending == 0
        assert state.snapshot()["queue_depth"] == 0

    asyncio.run(scenario())



def test_discord_queue_worker_cancellation_before_ack_releases_waiting_item():
    pytest.importorskip("discord")
    from orinoco.discord.worker import OrinocoDiscordClient

    async def scenario():
        queue = asyncio.Queue()
        state = DiscordAckQueueState()
        ready = asyncio.Event()
        processed = []

        async def process(message):
            processed.append(message)

        async def no_op(_message):
            return None

        harness = SimpleNamespace(
            queue=queue,
            queue_state=state,
            _process_message=process,
            _send_failure_notice=no_op,
            _cancel_ack=no_op,
        )
        state.reserve()
        queue.put_nowait(("waiting-for-ack", ready))
        worker = asyncio.create_task(OrinocoDiscordClient._queue_worker(harness))
        await asyncio.sleep(0)
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker
        await asyncio.wait_for(queue.join(), timeout=1)

        assert processed == []
        assert state.pending == 0
        assert state.snapshot()["queue_depth"] == 0

    asyncio.run(scenario())


def test_discord_queue_worker_continues_when_failure_notice_delivery_raises():
    pytest.importorskip("discord")
    from orinoco.discord.worker import OrinocoDiscordClient

    async def scenario():
        queue = asyncio.Queue()
        state = DiscordAckQueueState()
        processed = []
        notice_attempts = []

        async def process(message):
            processed.append(message)
            if message == "first":
                raise RuntimeError("private processing detail")

        async def failure_notice(message):
            notice_attempts.append(message)
            raise RuntimeError("private delivery detail")

        async def no_op(_message):
            return None

        harness = SimpleNamespace(
            queue=queue,
            queue_state=state,
            _process_message=process,
            _send_failure_notice=failure_notice,
            _cancel_ack=no_op,
        )
        for message in ("first", "second"):
            state.reserve()
            ready = asyncio.Event()
            ready.set()
            queue.put_nowait((message, ready))

        worker = asyncio.create_task(OrinocoDiscordClient._queue_worker(harness))
        await asyncio.wait_for(queue.join(), timeout=1)
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker

        assert processed == ["first", "second"]
        assert notice_attempts == ["first"]
        assert state.pending == 0
        assert state.snapshot()["queue_depth"] == 0

    asyncio.run(scenario())



def test_discord_unlink_during_inference_suppresses_the_reply(monkeypatch):
    pytest.importorskip("discord")
    import orinoco.discord.worker as worker

    async def scenario():
        inference_started = asyncio.Event()
        allow_inference_to_finish = asyncio.Event()
        replies = []
        account_lookups = 0

        def current_linked_user(_discord_id, **_kwargs):
            nonlocal account_lookups
            account_lookups += 1
            # The account is linked before inference and unlinked while it runs.
            return "customer-123" if account_lookups <= 2 else None

        async def run_chat_turn_stub(**_kwargs):
            inference_started.set()
            await allow_inference_to_finish.wait()
            return SimpleNamespace(
                answer="This answer must not be delivered.",
                web_sources=[],
                business_sources=[],
                conversation_id="conversation-123",
            )

        async def reply_stub(content, **_kwargs):
            replies.append(content)

        monkeypatch.setattr(worker, "discord_integration_enabled", lambda: True)
        monkeypatch.setattr(worker, "get_database_path", lambda: ":memory:")
        monkeypatch.setattr(worker, "get_discord_panel_customer_user_id", current_linked_user)
        monkeypatch.setattr(
            worker,
            "get_discord_guest_conversation_id",
            lambda *_args, **_kwargs: "conversation-123",
        )
        monkeypatch.setattr(
            worker,
            "build_manual_minecraft_reference",
            lambda **_kwargs: asyncio.sleep(0, result=None),
        )
        monkeypatch.setattr(
            worker,
            "build_hosting_reference_section",
            lambda **_kwargs: asyncio.sleep(0, result=None),
        )
        monkeypatch.setattr(worker, "run_chat_turn", run_chat_turn_stub)
        monkeypatch.setattr(worker, "format_research_sources", lambda answer, *_args: answer)
        monkeypatch.setattr(worker, "split_discord_message", lambda answer: [answer])

        message = SimpleNamespace(
            guild=None,
            author=SimpleNamespace(id=456),
            channel=SimpleNamespace(id=789),
            mentions=[],
            content="Hello Orinoco",
            reply=reply_stub,
        )
        harness = SimpleNamespace(
            user=SimpleNamespace(id=999),
            dm_support_enabled=True,
        )

        processing = asyncio.create_task(
            worker.OrinocoDiscordClient._process_message(harness, message)
        )
        await asyncio.wait_for(inference_started.wait(), timeout=1)
        # Simulate the customer unlinking their account before inference returns.
        allow_inference_to_finish.set()
        await asyncio.wait_for(processing, timeout=1)

        # Initial link lookup, pre-inference recheck, then post-inference revocation check.
        assert account_lookups == 3
        assert replies == []

    asyncio.run(scenario())



def test_discord_channel_policy_revoked_during_inference_suppresses_the_reply(monkeypatch):
    pytest.importorskip("discord")
    import orinoco.discord.worker as worker

    async def scenario():
        inference_started = asyncio.Event()
        allow_inference_to_finish = asyncio.Event()
        replies = []
        policy_lookups = 0

        def current_channel_policy(*_args, **_kwargs):
            nonlocal policy_lookups
            policy_lookups += 1
            # The channel is enabled through initial checks, then disabled while
            # inference is running. The final lookup must revoke delivery.
            return {
                "enabled": policy_lookups <= 2,
                "mode": "mention_only",
            }

        async def run_chat_turn_stub(**_kwargs):
            inference_started.set()
            await allow_inference_to_finish.wait()
            return SimpleNamespace(
                answer="This answer must not be delivered.",
                web_sources=[],
                business_sources=[],
                conversation_id="conversation-456",
            )

        async def reply_stub(content, **_kwargs):
            replies.append(content)

        bot_user = SimpleNamespace(id=999)
        monkeypatch.setattr(worker, "discord_integration_enabled", lambda: True)
        monkeypatch.setattr(worker, "get_database_path", lambda: ":memory:")
        monkeypatch.setattr(worker, "get_discord_channel_policy", current_channel_policy)
        monkeypatch.setattr(worker, "get_discord_panel_customer_user_id", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(worker, "get_or_create_discord_guest_user_id", lambda *_args, **_kwargs: "guest-456")
        monkeypatch.setattr(
            worker,
            "get_discord_guest_conversation_id",
            lambda *_args, **_kwargs: "conversation-456",
        )
        monkeypatch.setattr(
            worker,
            "build_manual_minecraft_reference",
            lambda **_kwargs: asyncio.sleep(0, result=None),
        )
        monkeypatch.setattr(
            worker,
            "build_hosting_reference_section",
            lambda **_kwargs: asyncio.sleep(0, result=None),
        )
        monkeypatch.setattr(worker, "run_chat_turn", run_chat_turn_stub)
        monkeypatch.setattr(worker, "format_research_sources", lambda answer, *_args: answer)
        monkeypatch.setattr(worker, "split_discord_message", lambda answer: [answer])

        message = SimpleNamespace(
            id=12345,
            guild=SimpleNamespace(id=111),
            author=SimpleNamespace(id=456, bot=False),
            channel=SimpleNamespace(id=789),
            webhook_id=None,
            mentions=[bot_user],
            content="Hello Orinoco",
            reply=reply_stub,
        )
        harness = SimpleNamespace(user=bot_user, dm_support_enabled=True)

        processing = asyncio.create_task(
            worker.OrinocoDiscordClient._process_message(harness, message)
        )
        await asyncio.wait_for(inference_started.wait(), timeout=1)
        allow_inference_to_finish.set()
        await asyncio.wait_for(processing, timeout=1)

        # Initial policy check, pre-inference recheck, and post-inference
        # revocation check. The third result denies the channel.
        assert policy_lookups == 3
        assert replies == []

    asyncio.run(scenario())



def test_discord_duplicate_message_id_is_admitted_only_once():
    pytest.importorskip("discord")
    from collections import OrderedDict

    from orinoco.discord.worker import OrinocoDiscordClient

    harness = SimpleNamespace(seen_messages=OrderedDict())
    mark_seen = OrinocoDiscordClient._mark_seen

    assert mark_seen(harness, "message-123") is True
    assert mark_seen(harness, "message-123") is False
    assert mark_seen(harness, "message-456") is True
    assert list(harness.seen_messages) == ["message-123", "message-456"]


def test_discord_duplicate_message_cache_remains_bounded():
    pytest.importorskip("discord")
    from collections import OrderedDict

    from orinoco.discord.worker import MAX_SEEN_MESSAGES, OrinocoDiscordClient

    harness = SimpleNamespace(seen_messages=OrderedDict())
    mark_seen = OrinocoDiscordClient._mark_seen

    for index in range(MAX_SEEN_MESSAGES + 1):
        assert mark_seen(harness, f"message-{index}") is True

    assert len(harness.seen_messages) == MAX_SEEN_MESSAGES
    assert "message-0" not in harness.seen_messages
    # The oldest ID is evicted deliberately; recent duplicate deliveries remain suppressed.
    assert mark_seen(harness, f"message-{MAX_SEEN_MESSAGES}") is False


def test_reassurance_settings_are_exposed_with_bilingual_defaults():
    from pathlib import Path

    source = Path("orinoco/admin/settings_catalog.py").read_text(encoding="utf-8")
    assert '"discord.reassurance_enabled"' in source
    assert '"discord.reassurance_delay_seconds"' in source
    assert '"discord.reassurance_message_en"' in source
    assert '"discord.reassurance_message_cy"' in source
    worker = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert "self.ack_settings.reassurance_enabled" in worker
    assert "self.ack_settings.reassurance_delay_seconds" in worker
    assert "detect_message_language(message.content)" in worker
    assert "await self._cancel_ack(message)" in worker


def test_reassurance_defaults_are_bilingual_and_enabled_by_default():
    from orinoco.discord.ack import DEFAULT_REASSURANCE_CY, DEFAULT_REASSURANCE_EN, DiscordAckSettings

    settings = DiscordAckSettings(2.0, "working", "queued", "error")
    assert settings.reassurance_enabled is True
    assert settings.reassurance_delay_seconds == 30.0
    assert settings.reassurance_message_en == DEFAULT_REASSURANCE_EN
    assert settings.reassurance_message_cy == DEFAULT_REASSURANCE_CY



def test_delayed_ack_sends_processing_then_one_welsh_reassurance(monkeypatch):
    pytest.importorskip("discord")
    import orinoco.discord.worker as worker
    from orinoco.discord.ack import DiscordAckSettings

    async def scenario():
        sent = []
        message = SimpleNamespace(content="Dw i angen help gyda fy ngweinydd")
        harness = SimpleNamespace(
            ack_settings=DiscordAckSettings(
                0, "processing", "queued", "error",
                reassurance_enabled=True,
                reassurance_delay_seconds=0,
                reassurance_message_en="still working",
                reassurance_message_cy="Dw i dal yn gweithio arno.",
            ),
            _message_is_authorised=lambda _message: asyncio.sleep(0, result=True),
            _send_ack=lambda _message, text: _record(sent, text),
        )
        monkeypatch.setattr(worker, "detect_message_language", lambda _message: "cy")
        await worker.OrinocoDiscordClient._delayed_ack(harness, message)
        assert sent == ["processing", "Dw i dal yn gweithio arno."]

    async def _record(sent, text):
        sent.append(text)

    asyncio.run(scenario())


def test_delayed_ack_for_queued_request_skips_redundant_processing_notice():
    pytest.importorskip("discord")
    from orinoco.discord.worker import OrinocoDiscordClient
    from orinoco.discord.ack import DiscordAckSettings

    async def scenario():
        sent = []
        async def send(_message, text):
            sent.append(text)
        harness = SimpleNamespace(
            ack_settings=DiscordAckSettings(
                0, "processing", "queued", "error",
                reassurance_enabled=True,
                reassurance_delay_seconds=0,
                reassurance_message_en="still working",
            ),
            _message_is_authorised=lambda _message: asyncio.sleep(0, result=True),
            _send_ack=send,
        )
        await OrinocoDiscordClient._delayed_ack(
            harness, SimpleNamespace(content="hello"), queued=True
        )
        assert sent == ["still working"]

    asyncio.run(scenario())


def test_cancel_ack_stops_pending_reassurance_task():
    pytest.importorskip("discord")
    from orinoco.discord.worker import OrinocoDiscordClient

    async def scenario():
        started = asyncio.Event()
        async def pending_ack():
            started.set()
            await asyncio.Event().wait()
        task = asyncio.create_task(pending_ack())
        harness = SimpleNamespace(ack_tasks={"message-1": task})
        await started.wait()
        await OrinocoDiscordClient._cancel_ack(
            harness, SimpleNamespace(id="message-1")
        )
        assert task.cancelled()
        assert harness.ack_tasks == {}

    asyncio.run(scenario())



def test_discord_status_post_feature_is_operator_disabled_by_default():
    from orinoco.admin.settings_catalog import SETTINGS

    setting = next(item for item in SETTINGS if item.key == "discord.status_posts_enabled")
    assert setting.default is False
    assert setting.kind == "boolean"
    assert setting.environment_name == "ORINOCO_DISCORD_STATUS_POSTS_ENABLED"



def test_status_post_commands_are_guild_scoped_and_check_customer_permissions():
    import ast
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    commands = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name in {"status_post", "status_post_off"}
    }
    assert set(commands) == {"status_post", "status_post_off"}

    setup = commands["status_post"]
    stop = commands["status_post_off"]
    for node in (setup, stop):
        decorators = [ast.unparse(item) for item in node.decorator_list]
        assert "app_commands.guild_only()" in decorators

    setup_source = ast.get_source_segment(source, setup)
    assert "discord.status_posts_enabled" in setup_source
    assert "acquire_hosting_monitoring_capacity_lease" in setup_source
    assert "release_hosting_monitoring_capacity_lease" in setup_source
    assert "update_hosting_monitoring_provider_state" in setup_source
    assert "PterodactylRateLimitError" in setup_source
    assert "lease_seconds=180" in setup_source
    assert "finally:" in setup_source
    assert "permissions.view_channel" in setup_source
    assert "permissions.send_messages" in setup_source
    assert "permissions.read_message_history" in setup_source
    assert "list_accessible_servers(current_origin, token)" in setup_source
    assert "sanitize_status_server_name(target.get(\"name\"))" in setup_source
    assert "enable_discord_server_status_subscription" in setup_source
    assert "set_discord_server_status_message" in setup_source
    assert "allowed_mentions=discord.AllowedMentions.none()" in setup_source
    assert "await post.delete()" in setup_source
    assert "Nothing was posted" in setup_source

    stop_source = ast.get_source_segment(source, stop)
    assert "list_discord_server_status_subscriptions" in stop_source
    assert "discord_user_id=discord_id" in stop_source
    assert "guild_id=str(interaction.guild_id)" in stop_source
    assert "disable_discord_server_status_subscription" in stop_source
    assert "str(item[\"guild_id\"])" not in stop_source
    assert "str(item[\"channel_id\"]) == str(interaction.channel_id)" in stop_source
    assert "str(item[\"server_identifier\"]) == server_identifier" in stop_source
    assert "discord.status_posts_enabled" not in stop_source
