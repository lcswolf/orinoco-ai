"""Bounded, in-memory text attachment intake for private Discord support.

This module deliberately does not persist uploads or execute/interpret them as code.
Only small, plain-text diagnostic/configuration files are accepted.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

MAX_ATTACHMENTS = 3
MAX_ATTACHMENT_BYTES = 64 * 1024
MAX_TOTAL_TEXT_CHARS = 48_000
ALLOWED_TEXT_SUFFIXES = frozenset({
    ".txt", ".log", ".cfg", ".conf", ".ini", ".properties",
    ".yml", ".yaml", ".json", ".toml", ".md",
})
_SECRET_LINE = re.compile(
    r"(?i)(\b(?:password|passwd|token|secret|api[_-]?key|authorization|"
    r"client[_-]?secret|private[_-]?key)\b\s*[:=]\s*)([^\s,;]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_DISCORD_TOKEN = re.compile(r"(?i)\b(?:mfa\.)?[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{20,}\b")


class SupportAttachmentError(ValueError):
    """An upload is unsupported or exceeds the bounded intake policy."""


def redact_support_secrets(text: str) -> str:
    """Redact common credential values before any upload reaches the model."""
    text = _SECRET_LINE.sub(r"\1[REDACTED]", text)
    text = _BEARER.sub("Bearer [REDACTED]", text)
    return _DISCORD_TOKEN.sub("[REDACTED_TOKEN]", text)


async def read_support_text_attachments(attachments: Iterable[object]) -> list[dict[str, str]]:
    """Read at most three small allowlisted UTF-8 text files without writing to disk."""
    items = list(attachments)
    if not items:
        return []
    if len(items) > MAX_ATTACHMENTS:
        raise SupportAttachmentError(f"Please send no more than {MAX_ATTACHMENTS} files at a time.")

    results: list[dict[str, str]] = []
    total_chars = 0
    for attachment in items:
        filename = str(getattr(attachment, "filename", "upload"))
        suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if suffix not in ALLOWED_TEXT_SUFFIXES:
            raise SupportAttachmentError(
                f"`{filename[:80]}` is not a supported text file. Send a TXT, LOG or text configuration file."
            )
        size = getattr(attachment, "size", None)
        if not isinstance(size, int) or size < 0 or size > MAX_ATTACHMENT_BYTES:
            raise SupportAttachmentError(
                f"`{filename[:80]}` is too large. Each file must be 64 KiB or smaller."
            )
        data = await attachment.read()
        if not isinstance(data, bytes) or len(data) > MAX_ATTACHMENT_BYTES:
            raise SupportAttachmentError("An attachment exceeded the allowed size.")
        try:
            decoded = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SupportAttachmentError(
                f"`{filename[:80]}` is not valid UTF-8 text."
            ) from exc
        if "\x00" in decoded:
            raise SupportAttachmentError(f"`{filename[:80]}` does not look like a plain-text file.")
        safe_text = redact_support_secrets(decoded).replace("\r\n", "\n").replace("\r", "\n")
        remaining = MAX_TOTAL_TEXT_CHARS - total_chars
        if remaining <= 0:
            raise SupportAttachmentError("The combined text in these files is too large.")
        safe_text = safe_text[:remaining]
        total_chars += len(safe_text)
        results.append({"filename": filename[:120], "text": safe_text})
    return results
