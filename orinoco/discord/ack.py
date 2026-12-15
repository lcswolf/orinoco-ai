"""Safe, administrator-configurable Discord processing acknowledgement text."""

from __future__ import annotations

import os
import time
from collections import deque
from dataclasses import dataclass
from typing import Mapping

DEFAULT_PROCESSING_MESSAGE = "👋 Got it! I'm working on your question now. Just a moment!"
DEFAULT_QUEUED_MESSAGE = "👋 Got it! Your question is queued and Orinoco will work on it as soon as the current request finishes."
DEFAULT_ERROR_MESSAGE = "Sorry, I couldn't complete that request. Please try again in a little while."
DEFAULT_REASSURANCE_EN = "Thanks for waiting — I haven't forgotten about your request. I'm still working on it."
DEFAULT_REASSURANCE_CY = "Diolch am aros — dw i heb anghofio am eich cais. Dw i dal yn gweithio arno."
MAX_ACK_TEXT = 1800


@dataclass(frozen=True)
class DiscordAckSettings:
    delay_seconds: float
    processing_message: str
    queued_message: str
    error_message: str
    reassurance_enabled: bool = True
    reassurance_delay_seconds: float = 30.0
    reassurance_message_en: str = DEFAULT_REASSURANCE_EN
    reassurance_message_cy: str = DEFAULT_REASSURANCE_CY


class DiscordAckQueueState:
    """Track accepted, waiting and active work using monotonic timestamps."""

    def __init__(self) -> None:
        self.pending = 0
        self._waiting: deque[float] = deque()
        self._active_since: float | None = None

    def reserve(self, *, now: float | None = None) -> bool:
        """Reserve one accepted request and timestamp its queue entry."""
        queued_behind_work = self.pending > 0
        self.pending += 1
        self._waiting.append(time.monotonic() if now is None else now)
        return queued_behind_work

    def start(self, *, now: float | None = None) -> None:
        """Mark the oldest waiting request as active."""
        if self._waiting:
            self._waiting.popleft()
        self._active_since = time.monotonic() if now is None else now

    def complete(self) -> None:
        """Release the active request, or an abandoned waiting reservation."""
        if self._active_since is not None:
            self._active_since = None
        elif self._waiting:
            self._waiting.popleft()
        if self.pending:
            self.pending -= 1

    def snapshot(self, *, now: float | None = None) -> dict[str, int | float]:
        """Return bounded queue progress metrics without request identifiers."""
        current = time.monotonic() if now is None else now
        oldest_wait = max(0.0, current - self._waiting[0]) if self._waiting else 0.0
        processing = max(0.0, current - self._active_since) if self._active_since is not None else 0.0
        return {
            "queue_depth": len(self._waiting),
            "oldest_wait_seconds": round(min(oldest_wait, 86400.0), 1),
            "processing_seconds": round(min(processing, 86400.0), 1),
        }


def _message(env: Mapping[str, str], key: str, default: str) -> str:
    value = env.get(key, "").strip()
    if not value:
        return default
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
        processing_message=_message(values, "ORINOCO_DISCORD_ACK_MESSAGE", DEFAULT_PROCESSING_MESSAGE),
        queued_message=_message(values, "ORINOCO_DISCORD_QUEUED_MESSAGE", DEFAULT_QUEUED_MESSAGE),
        error_message=_message(values, "ORINOCO_DISCORD_ERROR_MESSAGE", DEFAULT_ERROR_MESSAGE),
    )
