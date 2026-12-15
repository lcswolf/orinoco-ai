"""Small, curated answers for common game-administration questions.

Entries are deterministic and carry their source. Unknown questions fall through
to normal research/inference rather than being guessed here.
"""
from __future__ import annotations

import re
import unicodedata


def _normalise(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[a-z0-9]+", value))


_BEDROCK_FIRE_SPREAD_PATTERNS = (
    "turn off fire spread",
    "disable fire spread",
    "stop fire spreading",
    "stop fire spread",
    "prevent fire spread",
    "fire spread command",
    "fire spreading command",
    "atal fire spread",
)


def lookup_game_answer(message: str, *, language: str = "en") -> str | None:
    """Return a sourced answer for a known, high-confidence game FAQ."""
    question = _normalise(message)
    if not question or not any(term in question for term in ("minecraft", "bedrock")):
        return None
    if not any(pattern in question for pattern in _BEDROCK_FIRE_SPREAD_PATTERNS):
        return None

    if language == "cy":
        return (
            "Yn Minecraft Bedrock, defnyddia'r gorchymyn hwn i atal tân rhag "
            "lledaenu:\n\n"
            "`/gamerule dofiretick false`\n\n"
            "I'w alluogi eto, defnyddia `/gamerule dofiretick true`. "
            "Mae angen caniatâd gweithredwr (OP) neu ganiatâd cyfatebol.\n\n"
            "Ffynhonnell: https://learn.microsoft.com/en-us/minecraft/creator/documents/commandsintroduction"
        )
    return (
        "In Minecraft Bedrock, use this gamerule to stop fire from spreading:\n\n"
        "`/gamerule dofiretick false`\n\n"
        "To turn fire spread back on, use `/gamerule dofiretick true`. "
        "You need operator (OP) permissions or equivalent.\n\n"
        "Source: https://learn.microsoft.com/en-us/minecraft/creator/documents/commandsintroduction"
    )
