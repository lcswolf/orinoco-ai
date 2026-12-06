"""Pure policy and bounded admission helpers for the optional Discord text adapter."""

from __future__ import annotations

import time
from collections import OrderedDict, deque


def channel_policy_allows_message(
    policy: dict[str, object] | None,
    *,
    bot_mentioned: bool,
) -> bool:
    """Apply the current channel mode, including when rechecking queued work."""
    if policy is None or not bool(policy.get("enabled")):
        return False
    mode = policy.get("mode")
    if mode == "mention_only":
        return bot_mentioned
    return mode == "natural"


def should_handle_message(
    *,
    guild_id: str | None,
    author_is_bot: bool,
    webhook_id: str | None,
    policy: dict[str, object] | None,
    bot_mentioned: bool,
    content: str,
    is_dm: bool = False,
) -> bool:
    """Apply default-deny guild policy while permitting explicitly enabled DMs."""
    if author_is_bot or webhook_id is not None or not content.strip():
        return False
    if is_dm:
        return guild_id is None
    if guild_id is None:
        return False
    return channel_policy_allows_message(policy, bot_mentioned=bot_mentioned) and bool(content.strip())


class DiscordRateLimiter:
    """Bounded sliding-window limits per linked user and channel."""

    def __init__(
        self,
        *,
        user_limit: int = 10,
        channel_limit: int = 30,
        window_seconds: float = 60.0,
        max_keys: int = 10_000,
    ) -> None:
        self.user_limit = user_limit
        self.channel_limit = channel_limit
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._users: OrderedDict[str, deque[float]] = OrderedDict()
        self._channels: OrderedDict[str, deque[float]] = OrderedDict()

    def _queue(
        self,
        cache: OrderedDict[str, deque[float]],
        key: str,
    ) -> deque[float]:
        values = cache.get(key)
        if values is None:
            if len(cache) >= self.max_keys:
                cache.popitem(last=False)
            values = deque()
            cache[key] = values
        else:
            cache.move_to_end(key)
        return values

    def allow(self, user_id: str, channel_id: str, *, now: float | None = None) -> bool:
        timestamp = time.monotonic() if now is None else now
        user_queue = self._queue(self._users, user_id)
        channel_queue = self._queue(self._channels, channel_id)
        for queue in (user_queue, channel_queue):
            while queue and timestamp - queue[0] >= self.window_seconds:
                queue.popleft()
        if len(user_queue) >= self.user_limit or len(channel_queue) >= self.channel_limit:
            return False
        user_queue.append(timestamp)
        channel_queue.append(timestamp)
        return True


def split_discord_message(text: str, *, limit: int = 1900) -> list[str]:
    """Split long model replies into safe Discord message-sized chunks."""
    remaining = text.strip()
    chunks: list[str] = []
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit)
        if split_at < limit // 2:
            split_at = remaining.rfind(" ", 0, limit)
        if split_at < limit // 2:
            split_at = limit
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks
