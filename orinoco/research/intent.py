"""Conservative intent detection for automatic, freshness-aware research."""
from __future__ import annotations

import re


_FRESHNESS_PHRASES = (
    "up to date",
    "up-to-date",
    "latest version",
    "current version",
    "newest version",
    "latest release",
    "current release",
    "newest release",
    "is this the latest",
    "is this current",
    "has this been updated",
    "when was this released",
    "release notes",
    "changelog",
    "patch notes",
    "security advisory",
    "security update",
    "known vulnerability",
    "known bug",
    "known issue",
    "has this been fixed",
    "compatibility issue",
    "version compatible",
    "check for updates",
    "check the updates",
)

_EXPLICIT_RESEARCH_PHRASES = (
    "research this",
    "look this up",
    "look it up",
    "search the web",
    "search online",
    "check online",
    "check the internet",
    "check this error",
    "investigate this error",
    "find the cause",
    "find a fix",
    "find the latest",
    "check the latest",
    "check whether",
    "check if",
    "troubleshoot",
    "what does this error mean",
    "why am i getting",
    "why is this error",
)

_VERSION_TOKEN = re.compile(r"(?<![a-z0-9])v?\d+(?:\.\d+){1,4}(?![a-z0-9])", re.IGNORECASE)


def should_research(message: str, *, explicitly_requested: bool = False) -> bool:
    """Return whether a turn needs current public evidence.

    The detector is deliberately conservative: ordinary evergreen questions and
    greetings remain local-only, while explicit research, freshness, release,
    compatibility, security and troubleshooting requests are eligible.
    """
    if explicitly_requested:
        return True
    normalized = " ".join(message.casefold().split())[:4000]
    if not normalized:
        return False
    if any(phrase in normalized for phrase in _EXPLICIT_RESEARCH_PHRASES):
        return True
    if any(phrase in normalized for phrase in _FRESHNESS_PHRASES):
        return True
    has_version = _VERSION_TOKEN.search(normalized) is not None
    has_version_context = any(
        token in normalized
        for token in ("version", "release", "build", "patch", "minecraft", "plugin", "mod")
    )
    return has_version and has_version_context and any(
        token in normalized
        for token in ("latest", "current", "new", "update", "compatible", "supported")
    )
