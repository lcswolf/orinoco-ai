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


def _message(env: Mapping[str, str], key: str, default: str) -> str:
    value = env.get(key, "").strip()
    if not value:
        return default
    # Keep administrator-provided copy within Discord's message limit.
    return value[:MAX_ACK_TEXT]


def get_ack_settings(env: Mapping[str, str] | None = None) -> DiscordAckSettings:
    """Read bounded acknowledgement settings; invalid values fall back safely."""
    values = os.environ if env is None else env
    try:
        delay = float(values.get("ORINOCO_DISCORD_ACK_DELAY_SECONDS", "2.0"))
    except (TypeError, ValueError):
        delay = 2.0
    if not 0.5 <= delay <= 10.0:
        delay = 2.0
    return DiscordAckSettings(
        delay_seconds=delay,
        processing_message=_message(
            values, "ORINOCO_DISCORD_ACK_MESSAGE", DEFAULT_PROCESSING_MESSAGE
        ),
        queued_message=_message(
            values, "ORINOCO_DISCORD_QUEUED_MESSAGE", DEFAULT_QUEUED_MESSAGE
        ),
        error_message=_message(
            values, "ORINOCO_DISCORD_ERROR_MESSAGE", DEFAULT_ERROR_MESSAGE
        ),
    )
