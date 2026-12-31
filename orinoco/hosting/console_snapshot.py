"""Safe parsing primitives for private, receive-only Game Panel console snapshots.

This module does not open sockets or send WebSocket messages. The transport layer
must authenticate separately, request only documented log output, enforce a
strict deadline, and never emit command or power events.
"""
from __future__ import annotations

import re
from collections.abc import MutableSequence

MAX_CONSOLE_LINES = 80
MAX_CONSOLE_CHARS = 12_000
MAX_CONSOLE_EVENT_CHARS = 4_000

_REDACTIONS = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"), "[REDACTED BEARER TOKEN]"),
    (re.compile(r"(?i)\bptlc_[A-Za-z0-9]{8,}\b"), "[REDACTED API KEY]"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_ -]?key)\s*[:=]\s*[^\s,;]+"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)://([^:/\s]+):([^@/\s]+)@"), r"://[REDACTED]@"),
    (re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"), "[REDACTED EMAIL]"),
    (re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])"), "[REDACTED IP]"),
)


def redact_console_text(value: str) -> str:
    """Redact common credentials and personal identifiers before any display."""
    if not isinstance(value, str):
        raise TypeError("Console output must be text.")
    safe = value.replace("\x00", "")
    for pattern, replacement in _REDACTIONS:
        safe = pattern.sub(replacement, safe)
    return safe


def consume_console_event(
    payload: object,
    lines: MutableSequence[str],
    *,
    max_lines: int = MAX_CONSOLE_LINES,
    max_chars: int = MAX_CONSOLE_CHARS,
) -> str:
    """Consume one documented inbound event; never accepts outbound actions.

    Caller-supplied budgets may tighten, but never enlarge, the module's hard
    limits. Console output is split into actual lines before line/character
    accounting so a single multi-line event cannot bypass the line cap.
    """
    if (
        isinstance(max_lines, bool)
        or not isinstance(max_lines, int)
        or not 1 <= max_lines <= MAX_CONSOLE_LINES
        or isinstance(max_chars, bool)
        or not isinstance(max_chars, int)
        or not 1 <= max_chars <= MAX_CONSOLE_CHARS
    ):
        raise ValueError("Console snapshot limits are outside the supported bounds.")
    if not isinstance(payload, dict):
        raise ValueError("Malformed console event.")
    event = payload.get("event")
    args = payload.get("args", [])
    if not isinstance(event, str) or not isinstance(args, list):
        raise ValueError("Malformed console event.")

    if event == "auth success":
        return "authenticated"
    if event == "token expiring":
        return "token_expiring"
    if event == "token expired":
        return "token_expired"
    if event in {"status", "stats"}:
        return "ignored"
    if event != "console output":
        raise ValueError("Unsupported console event.")
    if not args or not isinstance(args[0], str):
        raise ValueError("Malformed console output.")

    raw_text = args[0][:MAX_CONSOLE_EVENT_CHARS]
    text = redact_console_text(raw_text)
    if not text:
        return "output"

    remaining_chars = max(0, max_chars - sum(len(line) for line in lines))
    remaining_lines = max(0, max_lines - len(lines))
    if remaining_chars <= 0 or remaining_lines <= 0:
        return "truncated"

    incoming_lines = text.splitlines()
    truncated = len(args[0]) > len(raw_text)
    for line in incoming_lines:
        if remaining_lines <= 0 or remaining_chars <= 0:
            truncated = True
            break
        if len(line) > remaining_chars:
            lines.append(line[:remaining_chars])
            truncated = True
            break
        lines.append(line)
        remaining_chars -= len(line)
        remaining_lines -= 1
    return "truncated" if truncated else "output"
