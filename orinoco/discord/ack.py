"""Safe, administrator-configurable Discord processing acknowledgement text."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

DEFAULT_PROCESSING_MESSAGE = "👋 Got it! I'm working on your question now. Just a moment!"
DEFAULT_QUEUED_MESSAGE = "👋 Got it! Your question is queued and Orinoco will work on it as soon as the current request finishes."
DEFAULT_ERROR_MESSAGE = "Sorry, I couldn't complete that request. Please try again in a little while."
MAX_ACK_TEXT = 1800


@dataclass(frozen=True)
class DiscordAckSettings:
    delay_seconds: float
    processing_message: str
    queued_message: str
    error_message: str


class DiscordAckQueueState:
    """Track accepted work, including the active request, on the event loop."""

    def __init__(self) -> None:
        self.pending = 0

    def reserve(self) -> bool:
        """Reserve one accepted request; return whether work was already pending."""
        queued_behind_work = self.pending > 0
        self.pending += 1
        return queued_behind_work

    def complete(self) -> None:
        """Release one request after its worker lifecycle has finished."""
        if self.pending:
            self.pending -= 1


def _message(env: Mapping[str, str], key: str, default: str) -> str:
    value = env.get(key, "").strip()
    if not value:
        return default
    return value[:MAX_ACK_TEXT]


def get_ack_settings(env: Mapping[str, str] | None = None) -> DiscordAckSettings:
    """Read bounded acknowledgement settings; invalid values fall back safely."""
    if env is None:
        from orinoco.runtime_settings import get_runtime_setting

        values = {
            "ORINOCO_DISCORD_ACK_DELAY_SECONDS": str(get_runtime_setting("discord.ack_delay_seconds")),
            "ORINOCO_DISCORD_ACK_MESSAGE": str(get_runtime_setting("discord.ack_message")),
            "ORINOCO_DISCORD_QUEUED_MESSAGE": str(get_runtime_setting("discord.queued_message")),
            "ORINOCO_DISCORD_ERROR_MESSAGE": str(get_runtime_setting("discord.error_message")),
        }
    else:
        values = env
    try:
        delay = float(values.get("ORINOCO_DISCORD_ACK_DELAY_SECONDS", "2.0"))
    except (TypeError, ValueError):
        delay = 2.0
    if not 0.5 <= delay <= 10.0:
        delay = 2.0
    return DiscordAckSettings(
        delay_seconds=delay,
        processing_message=_message(values, "ORINOCO_DISCORD_ACK_MESSAGE", DEFAULT_PROCESSING_MESSAGE),
        queued_message=_message(values, "ORINOCO_DISCORD_QUEUED_MESSAGE", DEFAULT_QUEUED_MESSAGE),
        error_message=_message(values, "ORINOCO_DISCORD_ERROR_MESSAGE", DEFAULT_ERROR_MESSAGE),
    )
