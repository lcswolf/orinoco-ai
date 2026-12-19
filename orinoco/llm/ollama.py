"""Small asynchronous client for Orinoco's private local Ollama service."""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from collections.abc import Sequence
from typing import Any

import httpx

from orinoco.adaptive_cpu import get_shared_adaptive_cpu_controller
from orinoco.events import emit_event
from orinoco.resources import get_resource_profile
from orinoco.runtime_settings import get_runtime_setting


logger = logging.getLogger(__name__)


def _record_inference_failure(
    error_code: str,
    failure_stage: str,
    model: str,
    *,
    http_status: int | None = None,
    response_shape: str | None = None,
    draft_signals: Sequence[str] | None = None,
    retry_attempt: int | None = None,
) -> None:
    """Record allowlisted inference failure metadata without request or response text."""
    safe_model = model[:100] if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}", model) else "unknown"
    safe_signals = sorted(set(draft_signals or ()).intersection({
        "reasoning_tag", "analysis_prefix", "instruction_narration",
        "planning_language", "draft_heading", "repetitive_output",
    }))
    emit_event(
        logger,
        "llm.request_failed",
        error_code=error_code,
        failure_stage=failure_stage,
        model=safe_model,
        http_status=http_status,
        response_shape=response_shape,
        draft_signals=safe_signals,
        retry_attempt=retry_attempt,
    )


class OllamaError(RuntimeError):
    """Raised when the local Ollama service cannot complete a chat request."""

    def __init__(self, message: str, *, error_code: str = "inference_failed", stage: str = "generation") -> None:
        super().__init__(message)
        self.error_code = error_code
        self.stage = stage


class OllamaContextError(OllamaError):
    """Raised when the current request cannot fit inside the configured model context."""


_OUTPUT_TOKEN_RESERVE = 512
_ALLOWED_EFFORT_REASONS = {
    "short_request", "routine_support", "diagnostic_or_long_input",
    "complex_investigation", "customer_requested_deeper_answer", "resource_pressure",
}
_GENERATION_BUDGETS = {
    # Keep thinking disabled for the currently supported Qwen direct-answer path.
    # These levels bound answer length and wall time; they do not enable hidden reasoning.
    # A short prompt can still require substantial prompt evaluation on CPU-only hosts.
    # Keep the compact output budget, but do not abort at the 90-second mark when
    # observed beta latency is already close to that threshold.
    "quick": (192, 150.0),
    "standard": (384, 180.0),
    "deep": (512, 300.0),
    "expert": (768, 420.0),
}
_CONTEXT_OVERHEAD_TOKENS = 64
_ESTIMATED_BYTES_PER_TOKEN = 3.5
_REFERENCE_CONTEXT_SHARE = 0.35
_MIN_PARTIAL_HISTORY_BYTES = 256

_INTERNAL_DRAFT_PATTERNS = (
    re.compile(r"\b(?:the instructions say|the system prompt|current turn language requirement)\b", re.IGNORECASE),
    re.compile(r"\b(?:i must|i should|i need to)\b.{0,100}\b(?:respond|reply|answer|craft|write|say|ensure|check|keep)\b", re.IGNORECASE),
    re.compile(r"\b(?:we are in .{0,30} language mode|user said .{0,40} in .{0,20} english|i don't have to switch)\b", re.IGNORECASE),
    re.compile(r"^\s*(?:[-*]\s*)?(?:important:|note:|let me check|i'll write|i will write)", re.IGNORECASE | re.MULTILINE),
    # Catch narration that describes the conversation and plans a reply without
    # using explicit analysis labels or first-person action phrasing.
    re.compile(r"\b(?:the user|user)\s+(?:has\s+)?(?:greeted|asked|said|used|requested|wants|needs)\b", re.IGNORECASE),
    re.compile(r"\b(?:let me recall|i(?:'ll| will) recall|the response should be|the response would be|make sure not to|avoid any markdown|the user might be|need to be friendly|so i should respond|the user is asking|the user's message is|let me check the response preferences|check for british english|the user didn't use|i think that's)\b", re.IGNORECASE),
)


def _internal_draft_signals(value: str) -> tuple[str, ...]:
    """Return safe rule identifiers for draft-like output; never return matched text."""
    text = value.strip()
    if not text:
        return ()
    signals: list[str] = []
    if re.search(r"<\s*/?think\s*>", text, re.IGNORECASE):
        signals.append("reasoning_tag")
    if re.search(r"^\s*(?:analysis|chain of thought)\s*:", text, re.IGNORECASE):
        signals.append("analysis_prefix")
    if _INTERNAL_DRAFT_PATTERNS[0].search(text):
        signals.append("instruction_narration")
    if _INTERNAL_DRAFT_PATTERNS[1].search(text) or _INTERNAL_DRAFT_PATTERNS[2].search(text):
        signals.append("planning_language")
    if _INTERNAL_DRAFT_PATTERNS[3].search(text):
        signals.append("draft_heading")
    if _INTERNAL_DRAFT_PATTERNS[4].search(text):
        signals.append("instruction_narration")
    if _INTERNAL_DRAFT_PATTERNS[5].search(text):
        signals.append("planning_language")
    return tuple(dict.fromkeys(signals))


def _strip_private_reasoning_blocks(value: str) -> str:
    """Remove complete Qwen-style think blocks before validating user-facing content.

    Qwen3 may place private reasoning in message.content as explicit <think> tags
    even when thinking is disabled. Keep only text outside balanced blocks; if
    the tags are malformed, leave the content untouched so validation rejects it.
    """
    tag_pattern = re.compile(r"<\s*(/?)\s*think\s*>", re.IGNORECASE)
    matches = list(tag_pattern.finditer(value))
    if not matches:
        return value

    depth = 0
    cursor = 0
    visible: list[str] = []
    for match in matches:
        if not match.group(1):
            if depth == 0:
                visible.append(value[cursor:match.start()])
            depth += 1
        else:
            if depth == 0:
                return value
            depth -= 1
            if depth == 0:
                cursor = match.end()
    if depth:
        return value
    visible.append(value[cursor:])
    return "".join(visible).strip()


def _looks_like_internal_draft(value: str) -> bool:
    """Detect model planning/instruction narration before it can reach a user."""
    signals = _internal_draft_signals(value)
    # Explicit reasoning markers are always rejected. For inferred drafts, require
    # both instruction narration and planning language. Generic headings or phrases
    # such as "example response" can occur in normal help answers.
    return bool({"reasoning_tag", "analysis_prefix"}.intersection(signals)) or {
        "instruction_narration", "planning_language"
    }.issubset(signals)

def _looks_like_repetitive_output(value: str) -> bool:
    """Detect long identical sentences repeated in a response without flagging short refrains."""
    if len(value.strip()) < 120:
        return False

    sentences = re.split(r"(?<=[.!?])\s+|\n+", value)
    normalized = [
        re.sub(r"[^\w\s]", "", re.sub(r"\s+", " ", sentence).casefold()).strip()
        for sentence in sentences
    ]
    counts: dict[str, int] = {}
    for sentence in normalized:
        if len(sentence) >= 32:
            counts[sentence] = counts.get(sentence, 0) + 1
            if counts[sentence] >= 2:
                return True
    return False


def _looks_like_unusable_response(value: str) -> bool:
    """Reject either internal drafting or obvious repeated-sentence loops."""
    return _looks_like_internal_draft(value) or _looks_like_repetitive_output(value)


def _truncate_utf8(value: str, maximum_bytes: int, *, keep_end: bool = False) -> str:
    """Trim UTF-8 text without returning a broken multi-byte character."""
    if maximum_bytes <= 0:
        return ""
    encoded = value.encode("utf-8")
    if len(encoded) <= maximum_bytes:
        return value
    selected = encoded[-maximum_bytes:] if keep_end else encoded[:maximum_bytes]
    return selected.decode("utf-8", errors="ignore")


def _fit_messages_to_context(
    messages: list[dict[str, str]],
    context_length: int,
    output_reserve: int = _OUTPUT_TOKEN_RESERVE,
) -> list[dict[str, str]]:
    """Keep system/latest messages and trim older history/reference data to a safe budget."""
    prompt_budget = int(
        (context_length - output_reserve - _CONTEXT_OVERHEAD_TOKENS)
        * _ESTIMATED_BYTES_PER_TOKEN
    )
    if len(messages) == 1 and messages[0]["role"] == "system":
        if len(messages[0]["content"].encode("utf-8")) > prompt_budget:
            raise OllamaContextError(
                "Orinoco's system instructions exceed the configured model context. "
                "Increase MODEL_CONTEXT.",
                error_code="context_overflow",
                stage="prompt_fit",
            )
        return messages

    system_messages = messages[:1] if messages and messages[0]["role"] == "system" else []
    latest_message = messages[-1:]
    middle_messages = messages[len(system_messages):-1]
    base_bytes = sum(len(item["content"].encode("utf-8")) for item in system_messages + latest_message)
    if base_bytes > prompt_budget:
        raise OllamaContextError(
            "Your current message is too long for the configured model context. "
            "Shorten it or increase MODEL_CONTEXT.",
            error_code="context_overflow",
            stage="prompt_fit",
        )

    remaining = prompt_budget - base_bytes
    reference_messages = [
        item for item in middle_messages
        if (
            item["role"] == "user"
            and item["content"].startswith("[ORINOCO REFERENCE CONTEXT")
        ) or (
            item["role"] == "assistant"
            and item["content"].startswith("[ORINOCO REFERENCE NOTES")
        )
    ]
    history_messages = [item for item in middle_messages if item not in reference_messages]

    # References are useful, but reserve at least half of the remaining budget
    # for recent conversation history.
    reference_budget = min(remaining // 2, int(prompt_budget * _REFERENCE_CONTEXT_SHARE))
    selected_references: list[dict[str, str]] = []
    truncation_marker = "\n[Reference context shortened to fit the model context.]"
    for item in reference_messages:
        if reference_budget < 128:
            break
        content_bytes = len(item["content"].encode("utf-8"))
        if content_bytes <= reference_budget:
            selected_references.append(item)
            reference_budget -= content_bytes
            remaining -= content_bytes
            continue
        content_budget = reference_budget - len(truncation_marker.encode("utf-8"))
        shortened = _truncate_utf8(item["content"], content_budget)
        if shortened:
            selected_references.append(
                {"role": item["role"], "content": shortened + truncation_marker}
            )
            used = len(selected_references[-1]["content"].encode("utf-8"))
            remaining -= used
        break

    selected_history: list[dict[str, str]] = []
    history_marker = "[Earlier conversation context shortened]\n"
    for item in reversed(history_messages):
        content_bytes = len(item["content"].encode("utf-8"))
        if content_bytes <= remaining:
            selected_history.append(item)
            remaining -= content_bytes
            continue
        if remaining >= _MIN_PARTIAL_HISTORY_BYTES:
            content_budget = remaining - len(history_marker.encode("utf-8"))
            shortened = _truncate_utf8(item["content"], content_budget, keep_end=True)
            if shortened:
                selected_history.append(
                    {"role": item["role"], "content": history_marker + shortened}
                )
        break

    selected_history.reverse()
    return system_messages + selected_history + selected_references + latest_message


class OllamaClient:
    """Send validated chat messages to the local Ollama service; no external inference provider is used."""
    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        context_length: int | None = None,
        timeout: float = 600.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved_model = model or str(get_runtime_setting("ai.model"))
        resolved_context = (
            context_length
            if context_length is not None
            else int(get_runtime_setting("ai.context"))
        )
        # Production inference is intentionally local-only. Tests may inject an
        # explicit mock base_url, but environment variables cannot redirect user
        # prompts to an external inference provider.
        resolved_url = base_url or "http://127.0.0.1:11434"
        if transport is None:
            parsed_url = urlsplit(resolved_url)
            if (
                parsed_url.scheme != "http"
                or parsed_url.hostname not in {"127.0.0.1", "::1", "localhost"}
                or parsed_url.port != 11434
                or parsed_url.username
                or parsed_url.password
                or parsed_url.query
                or parsed_url.fragment
            ):
                raise ValueError("the production Ollama endpoint must be loopback on port 11434")

        if not 1024 <= resolved_context <= 8192:
            raise ValueError("context_length must be between 1024 and 8192")
        if not resolved_model:
            raise ValueError("model must not be empty")

        self.model = resolved_model
        self.context_length = resolved_context
        self.keep_alive = str(get_runtime_setting("ai.keep_alive"))
        self.cpu_controller = get_shared_adaptive_cpu_controller(
            get_resource_profile().cpu_count,
            str(get_runtime_setting("ai.threads")),
            str(get_runtime_setting("ai.cpu_mode")),
        )
        self.num_threads = self.cpu_controller.threads
        self.last_metrics: dict[str, int | float | str | bool | None] | None = None
        self._client = httpx.AsyncClient(
            base_url=resolved_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            trust_env=False,
        )

    async def chat(
        self,
        messages: Sequence[dict[str, str]],
        *,
        _draft_retry: bool = False,
        effort: str = "standard",
        effort_reason: str = "routine_support",
        effort_downgraded: bool = False,
    ) -> str:
        """Validate and send chat messages, with one safe repair attempt for draft-like output."""
        if not messages:
            raise ValueError("at least one message is required")

        safe_messages: list[dict[str, str]] = []
        for message in messages:
            if not isinstance(message, dict):
                raise ValueError("each message must be an object")
            role = message.get("role")
            content = message.get("content")
            if role not in {"system", "user", "assistant"}:
                raise ValueError("message role must be system, user or assistant")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("message content must be a non-empty string")
            if len(content) > 16000:
                raise ValueError("message content exceeds the 16000-character limit")
            safe_messages.append({"role": role, "content": content})

        if effort not in _GENERATION_BUDGETS:
            raise ValueError("effort must be quick, standard, deep or expert")
        if effort_reason not in _ALLOWED_EFFORT_REASONS:
            raise ValueError("effort_reason is not an approved reason category")
        if not isinstance(effort_downgraded, bool):
            raise ValueError("effort_downgraded must be boolean")
        token_budget, timeout_budget = _GENERATION_BUDGETS[effort]
        # Keep output reservations proportional to the configured context so
        # even the Expert cap remains safe on smaller supported model contexts.
        token_budget = min(token_budget, max(128, self.context_length // 3))
        if _draft_retry:
            token_budget = min(384, max(128, self.context_length // 3))
            timeout_budget = 90.0
        fitted_messages = _fit_messages_to_context(
            safe_messages, self.context_length, output_reserve=token_budget
        )
        cpu_sample = self.cpu_controller.begin_request()
        request_threads = self.cpu_controller.threads
        started = time.perf_counter()
        try:
            response = await self._client.post(
                "/api/chat",
                timeout=timeout_budget,
                json={
                    "model": self.model,
                    "messages": fitted_messages,
                    "stream": False,
                    "keep_alive": self.keep_alive,
                    # Qwen3 is configured for direct answers. Keep the normal
                    # response budget generous, but bound the single repair attempt
                    # so a second draft cannot consume another full generation window.
                    "think": False,
                    "options": {
                        "num_ctx": self.context_length,
                        "num_predict": token_budget,
                        "num_thread": request_threads,
                        **({"temperature": 0.2} if _draft_retry else {}),
                    },
                },
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            _record_inference_failure("timeout", "transport", self.model)
            raise OllamaError("The local model request timed out.", error_code="timeout", stage="transport") from exc
        except httpx.HTTPStatusError as exc:
            _record_inference_failure("http_status", "transport", self.model, http_status=int(exc.response.status_code))
            raise OllamaError("The local model service returned an HTTP error.", error_code="http_status", stage="transport") from exc
        except httpx.HTTPError as exc:
            _record_inference_failure("connection_error", "transport", self.model)
            raise OllamaError("The local model service could not be reached.", error_code="connection_error", stage="transport") from exc

        try:
            payload: Any = response.json()
        except ValueError as exc:
            _record_inference_failure("invalid_json", "response_decode", self.model)
            raise OllamaError("The local model service returned invalid JSON.", error_code="invalid_json", stage="response_decode") from exc

        # Adapt only after generation completes; the selected value applies to the next request.
        self.num_threads = self.cpu_controller.finish_request(cpu_sample)
        if self.cpu_controller.consume_high_cpu_warning():
            emit_event(
                logger,
                "performance.high_cpu",
                cpu_percent=self.cpu_controller.last_cpu_percent,
                cpu_count=self.cpu_controller.cpu_count,
                inference_threads=request_threads,
            )

        if not isinstance(payload, dict):
            _record_inference_failure("invalid_payload", "response_validation", self.model, response_shape="not_object")
            raise OllamaError("The local model service returned an unexpected response.", error_code="invalid_payload", stage="response_validation")

        message = payload.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            _record_inference_failure("missing_content", "response_validation", self.model, response_shape="missing_message_content")
            raise OllamaError("The local model service returned an unexpected response.", error_code="missing_content", stage="response_validation")
        if not content.strip():
            _record_inference_failure("empty_answer", "response_validation", self.model, response_shape="empty_content")
            raise OllamaError(
                "The local AI model returned an empty final answer. Please try again; no chat message was saved.",
                error_code="empty_answer", stage="response_validation",
            )
        if len(content) > 16000:
            _record_inference_failure("answer_too_long", "response_validation", self.model)
            raise OllamaError(
                "The local AI model returned an answer that exceeds the 16,000-character chat limit. Please try a shorter request.",
                error_code="answer_too_long", stage="response_validation",
            )
        # Qwen3 can embed private reasoning in content despite think=False. Strip
        # only complete, balanced blocks; malformed tags remain subject to rejection.
        content = _strip_private_reasoning_blocks(content)
        if not content.strip():
            _record_inference_failure("empty_answer", "response_validation", self.model, response_shape="reasoning_only")
            raise OllamaError(
                "The local AI model returned no user-facing answer. Please try again; private reasoning was not shown or saved.",
                error_code="empty_answer", stage="response_validation",
            )
        if _looks_like_unusable_response(content):
            signals = list(_internal_draft_signals(content))
            if _looks_like_repetitive_output(content):
                signals.append("repetitive_output")
            if not _draft_retry:
                # Never feed the rejected model output back into context: it may
                # contain private reasoning. Retry the original conversation
                # once with the original system instructions and latest request.
                # Replaying fitted history/reference context is unnecessary and
                # can crowd out the short recovery instruction on small contexts.
                latest_message = fitted_messages[-1]
                system_message = next(
                    (
                        dict(item)
                        for item in fitted_messages
                        if item["role"] == "system" and item["content"].strip()
                    ),
                    None,
                )
                repair_instruction = (
                    "Answer the user's request immediately above. Return only the finished "
                    "user-facing answer. Do not repeat sentences or paragraphs. Do not include reasoning, analysis, planning, draft "
                    "notes, or commentary about instructions. Use the language requested "
                    "by the user."
                )
                # Keep the original system prompt byte-for-byte intact. Put the concise
                # recovery instruction directly after the original request, where it is
                # salient to smaller instruction-tuned models. Never replay rejected output.
                # Do not send a synthetic empty system message: Ollama's request
                # validator (and Orinoco's own input validation) require non-empty
                # content. Preserve the original system prompt only when one exists.
                retry_messages = [system_message] if system_message is not None else []
                if latest_message["role"] != "system":
                    retry_messages.append({
                        "role": "user",
                        "content": latest_message["content"] + "\n\n" + repair_instruction,
                    })
                emit_event(
                    logger,
                    "llm.response_retry",
                    model=self.model[:100],
                    retry_attempt=2,
                )
                try:
                    return await self.chat(
                        retry_messages, _draft_retry=True, effort=effort,
                        effort_reason=effort_reason,
                        effort_downgraded=effort_downgraded,
                    )
                except OllamaContextError as exc:
                    emit_event(
                        logger,
                        "llm.response_retry_failed",
                        error_code="retry_context_limit",
                        failure_stage="retry_context_fit",
                        model=self.model[:100],
                    )
                    raise OllamaError(
                        "The local model produced an unusable draft and its repair request could not fit the configured context. Shorten the request or increase MODEL_CONTEXT.",
                        error_code="retry_context_limit",
                        stage="response_validation",
                    ) from exc
            failure_code = (
                "repetitive_output" if "repetitive_output" in signals else "internal_draft"
            )
            _record_inference_failure(
                failure_code, "response_validation", self.model,
                draft_signals=signals, retry_attempt=2,
            )
            failure_message = (
                "The local AI model returned repetitive text even after one retry. Please try again; the unusable answer was not shown or saved."
                if failure_code == "repetitive_output"
                else "The local AI model returned internal drafting text even after one retry. Please try again; unfinished text was not shown or saved."
            )
            raise OllamaError(
                failure_message,
                error_code=failure_code, stage="response_validation",
            )

        # Ollama reports token counts and nanosecond timings. Keep only bounded,
        # numeric operational metadata; never retain prompts or generated text.
        def safe_count(key: str) -> int | None:
            value = payload.get(key)
            return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 1_000_000_000_000_000 else None

        prompt_tokens = safe_count("prompt_eval_count")
        reply_tokens = safe_count("eval_count")
        prompt_ns = safe_count("prompt_eval_duration")
        generation_ns = safe_count("eval_duration")
        total_ns = safe_count("total_duration")
        self.last_metrics = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": self.model[:100],
            "effort": effort,
            "effort_reason": effort_reason,
            "effort_downgraded": effort_downgraded,
            "generation_token_budget": token_budget,
            "inference_threads": request_threads,
            "cpu_percent": self.cpu_controller.last_cpu_percent,
            "cpu_count": self.cpu_controller.cpu_count,
            "prompt_tokens": prompt_tokens,
            "reply_tokens": reply_tokens,
            "prompt_eval_ms": round(prompt_ns / 1_000_000, 2) if prompt_ns is not None else None,
            "generation_ms": round(generation_ns / 1_000_000, 2) if generation_ns is not None else None,
            "total_model_ms": round(total_ns / 1_000_000, 2) if total_ns is not None else round((time.perf_counter() - started) * 1000, 2),
            "wall_time_ms": round((time.perf_counter() - started) * 1000, 2),
            "tokens_per_second": round(reply_tokens / (generation_ns / 1_000_000_000), 2)
                if reply_tokens is not None and generation_ns and generation_ns > 0 else None,
        }
        return content

    async def aclose(self) -> None:
        """Release the HTTP client and its pooled connections."""
        await self._client.aclose()
