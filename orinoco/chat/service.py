"""Transport-neutral local chat generation shared by web and external adapters."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from orinoco.llm.ollama import OllamaClient
from orinoco.llm.runtime import generation_lock
from orinoco.performance import record_generation

logger = logging.getLogger(__name__)

MemorySaver = Callable[[OllamaClient, int, list[dict[str, str]], str], Awaitable[list[str]]]


async def generate_chat_answer(
    messages: list[dict[str, str]],
    *,
    user_id: int,
    history: list[dict[str, str]],
    latest: str,
    auto_save_memories: bool,
    memory_saver: MemorySaver,
    client_factory: Callable[[], Any] = OllamaClient,
    lock: Any = generation_lock,
    database_path: Path | None = None,
    effort: str = "standard",
    effort_reason: str = "routine_support",
    effort_downgraded: bool = False,
) -> tuple[str, list[str]]:
    """Run one prepared, account-authorised chat turn through local inference.

    No FastAPI Request, browser session, CSRF token, or HTTP response is
    required. Callers must authorise the account and prepare only its context.
    Transport adapters remain responsible for admission and rate limits.
    """
    async with lock:
        client = client_factory()
        try:
            answer = (
                await client.chat(
                    messages, effort=effort,
                    effort_reason=effort_reason,
                    effort_downgraded=effort_downgraded,
                )
                if isinstance(client, OllamaClient)
                else await client.chat(messages)
            )
            # Snapshot immediately: optional memory extraction may issue another
            # model call and must not overwrite the user's reply measurements.
            record_generation(getattr(client, "last_metrics", None), database_path=database_path)
            try:
                saved_memories = (
                    await memory_saver(client, user_id, history, latest)
                    if auto_save_memories else []
                )
            except Exception:
                logger.exception("Automatic memory saving failed for user ID %s.", user_id)
                saved_memories = []
        finally:
            await client.aclose()
    return answer, saved_memories
