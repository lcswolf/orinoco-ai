"""Tests for bounded Discord processing acknowledgement configuration."""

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


def test_discord_worker_orders_queue_notice_before_processing_and_rechecks_access():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert "await acknowledgement_ready.wait()" in source
    assert "self.queue_state.reserve()" in source
    assert "await self._cancel_ack(message)" in source
    assert "channel_policy_allows_message(" in source
    assert "bot_mentioned=self.user in message.mentions" in source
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
    assert "await asyncio.gather(*background_tasks, return_exceptions=True)" in source
    assert "self.queue.get_nowait()" in source
    assert "self.queue.task_done()" in source
    assert "await super().close()" in source
