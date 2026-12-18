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
