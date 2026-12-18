"""Injectable adapter for Ask Orinoco model-turn generation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any


async def generate_support_answer(
    *,
    run_chat_turn: Callable[..., Awaitable[Any]],
    **turn_arguments: Any,
) -> Any:
    """Call the shared chat-turn service without hiding failures or retrying.

    Keeping the actual model boundary injectable lets tests exercise provider
    failures without loading a model or persisting customer conversations.
    """
    return await run_chat_turn(**turn_arguments)
