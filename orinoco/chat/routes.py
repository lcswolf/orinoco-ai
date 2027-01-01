"""Authenticated chat and conversation API."""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections import OrderedDict, deque
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request, status

from orinoco.auth.sessions import get_session_user
from pydantic import BaseModel, Field, field_validator

from orinoco.db import (
    User,
    create_conversation,
    delete_conversation,
    get_conversation,
    get_database_path,
    get_user_by_id,
    initialise_database,
    list_conversations,
)
from orinoco.llm.ollama import OllamaClient, OllamaContextError, OllamaError
from orinoco.llm.runtime import (
    generation_capacity, generation_lock,
    register_generation_slot, release_generation_slot,
)
from orinoco.research.searxng import SearXNGClient
from orinoco.chat.memory import extract_memory_candidates, save_automatic_memories as _save_automatic_memories
from orinoco.chat.turn import run_chat_turn
from orinoco.runtime_settings import get_runtime_setting
from orinoco.chat.context import ConversationNotFound, WebSearchUnavailable
from orinoco.hosting.context import (
    HOSTING_CHAT_GUIDANCE,
    build_hosting_reference_section,
)
from orinoco.hosting.manual_minecraft import build_manual_minecraft_reference
from orinoco.game_servers.discovery import build_game_availability_reference_with_panel
from orinoco.knowledge_sources import build_knowledge_reference
from orinoco.game_release_context import build_minecraft_release_context
from orinoco.rust_release_context import build_rust_release_context

router = APIRouter(prefix="/api", tags=["chat"])
logger = logging.getLogger(__name__)

# Local inference is deliberately serial on the initial VPS. Bound how quickly
# one account can add work to that queue; the reverse proxy adds an edge limit.
MAX_CHAT_REQUESTS_PER_MINUTE = int(get_runtime_setting("limits.chat_requests_per_minute"))
if not 1 <= MAX_CHAT_REQUESTS_PER_MINUTE <= 120:
    raise RuntimeError("ORINOCO_CHAT_REQUESTS_PER_MINUTE must be between 1 and 120.")
CHAT_RATE_WINDOW_SECONDS = 60
MAX_TRACKED_CHAT_USERS = 10_000
_chat_request_failures: OrderedDict[tuple[str, int], deque[float]] = OrderedDict()


def _check_chat_rate(user_id: int, database_key: str | None = None) -> None:
    """Limit one account to ten chat submissions per rolling minute."""
    now = time.monotonic()
    identity = (database_key or str(get_database_path()), user_id)
    failures = _chat_request_failures.get(identity)
    if failures is None:
        if len(_chat_request_failures) >= MAX_TRACKED_CHAT_USERS:
            _chat_request_failures.popitem(last=False)
        failures = deque()
        _chat_request_failures[identity] = failures
    else:
        _chat_request_failures.move_to_end(identity)

    while failures and now - failures[0] >= CHAT_RATE_WINDOW_SECONDS:
        failures.popleft()
    if len(failures) >= MAX_CHAT_REQUESTS_PER_MINUTE:
        retry_after = max(1, int(CHAT_RATE_WINDOW_SECONDS - (now - failures[0])))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Orinoco is receiving messages too quickly. Please wait before sending another.",
            headers={"Retry-After": str(retry_after)},
        )
    failures.append(now)

class NewConversationRequest(BaseModel):
    """Request fields used when creating a new conversation."""
    title: str = Field(default="New conversation", min_length=1, max_length=80)


class ChatRequest(BaseModel):
    """Validated chat input and optional conversation identifier."""
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = Field(default=None, ge=1)
    # Web search is opt-in for each message because queries leave the private VPS.
    web_search: bool = False
    deeper_answer: bool = False

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        """Reject empty chat messages after trimming whitespace."""
        if not value.strip():
            raise ValueError("message must not be blank")
        return value


async def _reserve_generation_slot() -> AsyncIterator[None]:
    """Reserve one active-or-waiting chat slot, rejecting overload promptly."""
    try:
        await asyncio.wait_for(generation_capacity.acquire(), timeout=0.05)
    except TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Orinoco is busy with other requests. Please wait a moment and try again.",
            headers={"Retry-After": "5"},
        ) from exc
    register_generation_slot()
    try:
        yield
    finally:
        release_generation_slot()
        generation_capacity.release()


def _require_csrf(request: Request) -> None:
    """Require a valid CSRF token before accepting a chat mutation."""
    expected = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token")
    if (
        not isinstance(expected, str)
        or not isinstance(supplied, str)
        or not hmac.compare_digest(expected, supplied)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your security token has expired. Refresh the page and try again.",
        )


def _current_user(request: Request) -> User:
    """Resolve the active account from a session that has not been revoked."""
    return get_session_user(request)


@router.get("/conversations")
async def conversations(request: Request) -> dict[str, object]:
    """List only conversations belonging to the signed-in account."""
    user = _current_user(request)
    return {
        "conversations": list_conversations(
            user.id,
            database_path=get_database_path(),
        )
    }


@router.post("/conversations")
async def new_conversation(
    payload: NewConversationRequest,
    request: Request,
) -> dict[str, object]:
    """Create a conversation owned by the signed-in account."""
    _require_csrf(request)
    user = _current_user(request)
    conversation_id = create_conversation(
        user.id,
        title=payload.title,
        database_path=get_database_path(),
    )
    return {"id": conversation_id, "title": " ".join(payload.title.split())[:80]}


@router.get("/conversations/{conversation_id}")
async def conversation_detail(
    conversation_id: int,
    request: Request,
) -> dict[str, object]:
    """Return a conversation only when it belongs to the signed-in account."""
    user = _current_user(request)
    conversation = get_conversation(
        user.id,
        conversation_id,
        database_path=get_database_path(),
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation



@router.delete("/conversations/{conversation_id}")
async def remove_conversation(conversation_id: int, request: Request) -> dict[str, bool]:
    """Delete a conversation and its messages only when the signed-in account owns it."""
    _require_csrf(request)
    user = _current_user(request)
    deleted = delete_conversation(
        user.id,
        conversation_id,
        database_path=get_database_path(),
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"deleted": True}


@router.post("/chat", dependencies=[Depends(_reserve_generation_slot)])
async def chat(payload: ChatRequest, request: Request) -> dict[str, object]:
    """Authenticate the web request and delegate the account-owned turn."""
    _require_csrf(request)
    user = _current_user(request)
    database_path = get_database_path()
    if payload.deeper_answer and payload.conversation_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A deeper answer requires an existing conversation.",
        )
    _check_chat_rate(user.id, str(database_path))
    started = time.monotonic()
    logger.info(
        "Chat request started",
        extra={
            "event_code": "chat.started",
            "web_search": bool(payload.web_search),
            "deeper_answer": bool(payload.deeper_answer),
            "existing_conversation": payload.conversation_id is not None,
        },
    )

    try:
        manual_minecraft_reference = await build_manual_minecraft_reference(
            message=payload.message,
            authenticated_user_id=user.id,
        )
        hosting_reference = (
            None if manual_minecraft_reference is not None
            else await build_hosting_reference_section(
                user_id=user.id,
                message=payload.message,
                database_path=database_path,
            )
        )
        game_availability_reference = await build_game_availability_reference_with_panel(
            payload.message, database_path=database_path
        )
        knowledge_reference = build_knowledge_reference(payload.message, database_path=database_path)
        release_reference, release_guidance = await build_minecraft_release_context(
            payload.message, database_path=database_path
        )
        rust_release_reference, rust_release_guidance = await build_rust_release_context(
            payload.message, database_path=database_path
        )
        turn = await run_chat_turn(
            user_id=user.id,
            message=payload.message,
            conversation_id=payload.conversation_id,
            web_search=payload.web_search,
            database_path=database_path,
            deeper_answer=payload.deeper_answer,
            search_client_factory=SearXNGClient,
            memory_saver=_save_automatic_memories,
            client_factory=OllamaClient,
            lock=generation_lock,
            additional_reference_sections=[
                section for section in (
                    manual_minecraft_reference, hosting_reference, game_availability_reference, knowledge_reference,
                )
                if section is not None
            ] or None,
            additional_public_reference_sections=[
                section for section in (release_reference, rust_release_reference)
                if section is not None
            ] or None,
            additional_public_system_guidance="\n".join(
                guidance for guidance in (release_guidance, rust_release_guidance)
                if guidance
            ) or None,
            additional_system_guidance=(
                (HOSTING_CHAT_GUIDANCE if hosting_reference is not None else "")
                + (
                    "\nFor this turn, a manual Minecraft status result may be attached. "
                    "Report its exact outcome. Never claim a check occurred if the "
                    "reference says disabled, blocked, timed out or unavailable. "
                    "A timeout or unreachable endpoint is not proof the server is offline."
                    if manual_minecraft_reference is not None else ""
                )
                or None
            ),
            # Live hosting/status data is reference-only, never a memory source.
            allow_auto_save_memories=(
                hosting_reference is None and manual_minecraft_reference is None and bool(get_runtime_setting("privacy.auto_save_memories"))
            ),
        )
    except ConversationNotFound as exc:
        logger.warning(
            "Chat request rejected (conversation not found)",
            extra={"event_code": "chat.failed", "error_code": "conversation_not_found", "failure_stage": "persistence", "latency_ms": round((time.monotonic() - started) * 1000, 2)},
        )
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WebSearchUnavailable as exc:
        logger.warning(
            "Chat request could not complete optional research",
            extra={"event_code": "chat.failed", "error_code": "web_search_unavailable", "failure_stage": "context", "latency_ms": round((time.monotonic() - started) * 1000, 2)},
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OllamaContextError as exc:
        logger.warning(
            "Chat request exceeded model context",
            extra={"event_code": "chat.failed", "error_code": "context_overflow", "failure_stage": "generation", "latency_ms": round((time.monotonic() - started) * 1000, 2)},
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except OllamaError as exc:
        logger.error(
            "Chat request failed during local inference",
            extra={"event_code": "chat.failed", "error_code": getattr(exc, "error_code", "inference_failed"), "failure_stage": getattr(exc, "stage", "generation"), "latency_ms": round((time.monotonic() - started) * 1000, 2)},
        )
        raise HTTPException(
            status_code=503,
            detail="Orinoco could not produce a valid reply from its local AI model. Please try again shortly.",
        ) from exc
    except Exception as exc:
        logger.error(
            "Chat request failed unexpectedly (exception=%s)",
            type(exc).__name__,
            extra={"event_code": "chat.failed", "error_code": "internal_error", "failure_stage": "turn", "latency_ms": round((time.monotonic() - started) * 1000, 2)},
        )
        raise

    logger.info(
        "Chat request completed",
        extra={"event_code": "chat.completed", "latency_ms": round((time.monotonic() - started) * 1000, 2)},
    )
    return {
        "conversation_id": turn.conversation_id,
        "user_message": payload.message,
        "assistant_message": turn.answer,
        "saved_memories": turn.saved_memories,
        "web_sources": turn.web_sources,
        "business_sources": turn.business_sources,
        "deeper_answer": payload.deeper_answer,
    }
