"""Privacy-conscious structured logging for Orinoco.

Only operational metadata is emitted. Callers must never pass prompts, chat
content, memory values, document text, credentials or request headers.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import stat
import sys
import uuid
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_request_id: contextvars.ContextVar[str] = contextvars.ContextVar("orinoco_request_id", default="-")

_SECRET_PATTERNS = (
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:password|passwd|token|secret|api[_-]?key|backup[_-]?key|authorization|cookie)\s*[=:]\s*)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(https?://)[^/@\s]+:[^/@\s]+@"), r"\1[REDACTED]@"),
)


def redact_text(value: str) -> str:
    """Redact common credential forms from operational messages and tracebacks."""
    redacted = value
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class RedactingFilter(logging.Filter):
    """Redact message arguments and exception text before any handler emits them."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = "Log message could not be safely rendered"
        record.msg = redact_text(rendered)
        record.args = ()
        if record.exc_info:
            import traceback

            record.exc_text = redact_text("".join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        record.request_id = _request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    """Render a small, stable allowlist of structured operational fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name[:80],
            "message": record.getMessage()[:2000],
            "request_id": getattr(record, "request_id", "-"),
        }
        event_code = getattr(record, "event_code", None)
        if isinstance(event_code, str) and re.fullmatch(r"[a-z0-9_.-]{1,80}", event_code):
            payload["event_code"] = event_code
        for key, minimum, maximum, integer_only in (
            ("cpu_percent", 0, 100, False),
            ("cpu_count", 1, 256, True),
            ("inference_threads", 1, 64, True),
            ("http_status", 100, 599, True),
            ("latency_ms", 0, 3_600_000, False),
            ("retry_attempt", 1, 2, True),
            ("memory_limit_bytes", 0, 9_223_372_036_854_775_807, True),
            ("settings_count", 0, 10_000, True),
            ("identity_version", 0, 2_147_483_647, True),
        ):
            value = getattr(record, key, None)
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and minimum <= value <= maximum
                and (not integer_only or isinstance(value, int))
            ):
                payload[key] = value
        # Pterodactyl permission diagnostics are deliberately limited to
        # booleans, bounded counts and Orinoco's narrow power permission allowlist.
        for key in (
            "permission_meta_present",
            "owner_flag_present",
            "owner_flag_value",
            "user_permissions_present",
            "user_permissions_is_list",
        ):
            value = getattr(record, key, None)
            if isinstance(value, bool):
                payload[key] = value
        permission_count = getattr(record, "user_permissions_count", None)
        if isinstance(permission_count, int) and not isinstance(permission_count, bool) and 0 <= permission_count <= 100:
            payload["user_permissions_count"] = permission_count
        required_permission = getattr(record, "required_permission", None)
        allowed_permissions = {"control.start", "control.stop", "control.restart"}
        if isinstance(required_permission, str) and required_permission in allowed_permissions:
            payload["required_permission"] = required_permission
        granted_permissions = getattr(record, "granted_permissions", None)
        if isinstance(granted_permissions, (list, tuple, set)):
            safe_permissions = sorted(
                value for value in granted_permissions
                if isinstance(value, str) and value in allowed_permissions
            )
            if safe_permissions:
                payload["granted_permissions"] = safe_permissions
        # Explicitly allowlisted classifications only; never serialize arbitrary extras.
        for key, pattern in (
            ("app_version", r"[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}"),
            ("build_id", r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"),
            ("error_code", r"[a-z0-9_.-]{1,64}"),
            ("failure_stage", r"[a-z0-9_.-]{1,64}"),
            ("stage", r"[a-z0-9_.-]{1,64}"),
            ("correlation_id", r"[A-Za-z0-9_-]{8,64}"),
            ("response_shape", r"[a-z0-9_.-]{1,64}"),
            ("model", r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}"),
        ):
            value = getattr(record, key, None)
            if isinstance(value, str) and re.fullmatch(pattern, value):
                payload[key] = value
        draft_signals = getattr(record, "draft_signals", None)
        allowed_draft_signals = {
            "reasoning_tag", "analysis_prefix", "instruction_narration",
            "planning_language", "draft_heading", "repetitive_output",
        }
        if isinstance(draft_signals, (list, tuple, set)):
            safe_signals = sorted(
                item for item in draft_signals
                if isinstance(item, str) and item in allowed_draft_signals
            )
            if safe_signals:
                payload["draft_signals"] = safe_signals
        if record.exc_text:
            payload["exception"] = record.exc_text[-8000:]
        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


class PrivateRotatingFileHandler(RotatingFileHandler):
    """Rotating UTF-8 log handler that refuses symlinks and restricts file mode."""

    def _open(self):
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(self.baseFilename, flags, 0o600)
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode):
                raise OSError("Orinoco log path must be a regular file")
            os.fchmod(descriptor, 0o600)
            return os.fdopen(descriptor, self.mode, encoding=self.encoding, errors=self.errors)
        except Exception:
            os.close(descriptor)
            raise


def _log_directory() -> Path:
    """Place logs beside the configured database on the persistent data volume."""
    from orinoco.db import get_database_path

    return get_database_path().parent / "logs"


def _prepare_log_directory(directory: Path) -> None:
    """Create a private log directory and secure it through a no-follow descriptor."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(directory, flags)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISDIR(opened.st_mode):
            raise OSError("Orinoco log path must be a real directory")
        os.fchmod(descriptor, 0o700)
    finally:
        os.close(descriptor)


def _attach_redaction_filter_to_existing_handlers() -> None:
    """Protect named loggers configured by the server before Orinoco starts."""
    redactor = RedactingFilter()
    for candidate in logging.root.manager.loggerDict.values():
        if not isinstance(candidate, logging.Logger):
            continue
        # Application loggers must use the root JSON console/file handlers.
        # A preconfigured named handler can otherwise emit plain text and
        # bypass the persistent structured log entirely.
        if candidate.name == "orinoco" or candidate.name.startswith("orinoco."):
            candidate.handlers.clear()
            candidate.propagate = True
            continue
        for handler in candidate.handlers:
            if not any(isinstance(item, RedactingFilter) for item in handler.filters):
                handler.addFilter(redactor)


def configure_logging(*, log_filename: str = "orinoco.log") -> None:
    """Configure redacted stdout and a process-specific bounded persistent log.

    Separate supervised processes must use separate files: RotatingFileHandler
    rotation is not safe when multiple processes write to the same file.
    """
    if log_filename not in {"orinoco.log", "discord-worker.log"}:
        raise ValueError("Unsupported Orinoco log filename.")
    root = logging.getLogger()
    if getattr(root, "_orinoco_logging_configured", False):
        return

    root.handlers.clear()
    root.setLevel(logging.INFO)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(JsonFormatter())
    console.addFilter(RedactingFilter())
    root.addHandler(console)

    try:
        directory = _log_directory()
        _prepare_log_directory(directory)
        file_handler = PrivateRotatingFileHandler(
            directory / log_filename,
            maxBytes=1024 * 1024,
            backupCount=3,
            encoding="utf-8",
            delay=False,
        )
        file_handler.setFormatter(JsonFormatter())
        file_handler.addFilter(RedactingFilter())
        root.addHandler(file_handler)
    except OSError:
        console.stream.write(
            '{"level":"WARNING","logger":"orinoco.logging",'
            '"message":"Persistent log file unavailable; using console logging only"}\n'
        )
        console.flush()

    # Uvicorn and other server components may configure named, non-propagating
    # loggers before the application imports. Their handlers do not pass through
    # the root handler, so apply the same redaction boundary directly to them.
    _attach_redaction_filter_to_existing_handlers()
    root._orinoco_logging_configured = True  # type: ignore[attr-defined]


def current_request_id() -> str:
    """Return the current request correlation ID for response headers."""
    return _request_id.get()


def set_request_id(value: str | None = None) -> contextvars.Token[str]:
    """Set a validated correlation ID for the current async request context."""
    candidate = value or uuid.uuid4().hex
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", candidate):
        candidate = uuid.uuid4().hex
    return _request_id.set(candidate)


def reset_request_id(token: contextvars.Token[str]) -> None:
    """Restore the previous request correlation context."""
    _request_id.reset(token)
