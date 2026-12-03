"""Transport-neutral orchestration for one authorised Orinoco chat turn."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from orinoco.chat.context import (
    ConversationNotFound,
    WebSearchUnavailable,
    build_chat_context,
)
from orinoco.chat.memory import save_automatic_memories
from orinoco.chat.service import generate_chat_answer
from orinoco.db import create_conversation, save_exchange
from orinoco.llm.ollama import OllamaClient
from orinoco.llm.runtime import generation_lock
from orinoco.research.searxng import SearXNGClient
from orinoco.runtime_settings import get_runtime_setting


@dataclass(frozen=True)
class ChatTurnResult:
    """Persisted result of a chat turn, independent of its transport."""

    conversation_id: int
    answer: str
    saved_memories: list[str]
    web_sources: list[dict[str, str]]


async def run_chat_turn(
    *,
    user_id: int,
    message: str,
    conversation_id: int | None,
    web_search: bool,
    database_path: Path,
    search_client_factory: Callable[[], Any] = SearXNGClient,
    memory_saver: Callable[..., Any] = save_automatic_memories,
    client_factory: Callable[[], Any] = OllamaClient,
    lock: Any = generation_lock,
    additional_reference_sections: list[str] | None = None,
    additional_system_guidance: str | None = None,
    allow_auto_save_memories: bool = True,
) -> ChatTurnResult:
    """Build private context, generate locally and persist the user's exchange.

    Callers must first authenticate/resolve the Orinoco account and apply their
    transport-specific rate and queue admission controls. This function has no
    HTTP request, cookie, CSRF or Discord credential dependency.
    """
    context = await build_chat_context(
        user_id=user_id,
        message=message,
        conversation_id=conversation_id,
        web_search=web_search,
        database_path=database_path,
        search_client_factory=search_client_factory,
        additional_reference_sections=additional_reference_sections,
        additional_system_guidance=additional_system_guidance,
    )
    answer, saved_memories = await generate_chat_answer(
        context.messages,
        user_id=user_id,
        history=context.history,
        latest=message,
        auto_save_memories=(
            bool(context.preferences["auto_save_memories"])
            and allow_auto_save_memories
            and bool(get_runtime_setting("privacy.auto_save_memories"))
        ),
        memory_saver=memory_saver,
        client_factory=client_factory,
        lock=lock,
    )

    if conversation_id is None:
        title = " ".join(message.split())[:60] or "New conversation"
        conversation_id = create_conversation(
            user_id,
            title=title,
            database_path=database_path,
        )

    saved = save_exchange(
        user_id,
        conversation_id,
        message,
        answer,
        database_path=database_path,
    )
    if not saved:
        raise ConversationNotFound("Conversation not found.")

    return ChatTurnResult(
        conversation_id=conversation_id,
        answer=answer,
        saved_memories=saved_memories,
        web_sources=context.web_sources,
    )
