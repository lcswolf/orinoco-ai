"""Conservative extraction of a numeric version token from server status text.

The result is only a server-reported hint. It is never authoritative installed
version evidence and must not be used as an update target.
"""
from __future__ import annotations

import re

_SAFE_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .+_()/-]{0,63}$")
_VERSION_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])((?:[0-9]{1,3}\.){1,3}[0-9]{1,4}(?:[-+][A-Za-z0-9.-]+)?)(?![A-Za-z0-9])"
)


def extract_reported_game_version(value: object) -> str | None:
    """Return one unambiguous numeric version token from a bounded safe label."""
    if not isinstance(value, str):
        return None
    label = value.strip()
    if not label or len(label) > 64 or not _SAFE_LABEL.fullmatch(label):
        return None
    versions = set(_VERSION_TOKEN.findall(label))
    if len(versions) != 1:
        return None
    return next(iter(versions))


_STARTUP_VERSION_PATTERNS = (
    re.compile(
        r"(?:Starting Minecraft server version|Starting minecraft server version)\s+"
        r"((?:[0-9]{1,3}\.){1,3}[0-9]{1,4}(?:[-+][A-Za-z0-9.-]+)?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"Loading Minecraft\s+"
        r"((?:[0-9]{1,3}\.){1,3}[0-9]{1,4}(?:[-+][A-Za-z0-9.-]+)?)\s+with\s+"
        r"(?:Fabric|Quilt)\s+Loader",
        re.IGNORECASE,
    ),
)


def parse_minecraft_java_startup_version(log_text: object) -> str | None:
    """Extract one version only from recognised startup lines in a bounded log prefix."""
    if not isinstance(log_text, str) or len(log_text.encode("utf-8", errors="ignore")) > 16 * 1024:
        return None
    if any(ord(char) < 32 and char not in "\r\n\t" for char in log_text):
        return None
    versions: set[str] = set()
    for line in log_text.splitlines():
        if len(line) > 1024:
            continue
        for pattern in _STARTUP_VERSION_PATTERNS:
            match = pattern.search(line)
            if match:
                version = extract_reported_game_version(match.group(1))
                if version:
                    versions.add(version)
    return next(iter(versions)) if len(versions) == 1 else None
