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


_BEDROCK_RULES = (
    (
        ("turn off fire spread", "disable fire spread", "stop fire spreading",
         "stop fire spread", "prevent fire spread", "fire spread command",
         "fire spreading command", "atal fire spread"),
        "dofiretick", "fire spreading", "lledaeniad tân", "false",
        "true",
    ),
    (
        ("keep inventory", "keep items after death", "keep my items when i die",
         "cadw rhestr eiddo", "cadw eitemau ar ôl marw"),
        "keepinventory", "keeping a player's inventory after death",
        "cadw rhestr eiddo chwaraewr ar ôl marw", "true", "false",
    ),
    (
        ("stop mob spawning", "disable mob spawning", "turn off mob spawning",
         "prevent mobs spawning", "atal silio mobs", "diffodd silio mobs"),
        "domobspawning", "natural mob spawning", "silio mobs naturiol",
        "false", "true",
    ),
    (
        ("stop weather changing", "stop the weather cycle", "disable weather cycle", "turn off weather cycle",
         "keep the weather the same", "atal cylch tywydd", "diffodd cylch tywydd"),
        "doweathercycle", "the weather cycle", "cylch y tywydd",
        "false", "true",
    ),
    (
        ("stop day night cycle", "freeze the day night cycle", "disable daylight cycle", "freeze time",
         "stop time changing", "atal cylch dydd", "rhewi amser"),
        "dodaylightcycle", "the day and night cycle", "cylch dydd a nos",
        "false", "true",
    ),
    (
        ("turn off pvp", "disable pvp", "stop players attacking each other",
         "diffodd pvp", "atal pvp"),
        "pvp", "player-versus-player damage", "difrod chwaraewr yn erbyn chwaraewr",
        "false", "true",
    ),
    (
        ("show coordinates", "turn on coordinates", "enable coordinates",
         "dangos cyfesurynnau", "troi cyfesurynnau ymlaen"),
        "showcoordinates", "the coordinate display", "dangos cyfesurynnau",
        "true", "false",
    ),
)


def lookup_game_answer(message: str, *, language: str = "en") -> str | None:
    """Return a sourced answer for a known, high-confidence Bedrock gamerule FAQ."""
    question = _normalise(message)
    if not question or not any(term in question for term in ("minecraft", "bedrock")):
        return None
    for phrases, rule, effect, effect_cy, value, opposite in _BEDROCK_RULES:
        if any(_normalise(phrase) in question for phrase in phrases):
            if language == "cy":
                return (
                    f"Yn Minecraft Bedrock, defnyddia'r gamerule hwn i newid {effect_cy}:\n\n"
                    f"`/gamerule {rule} {value}`\n\n"
                    f"I wrthdroi'r newid, defnyddia `/gamerule {rule} {opposite}`.\n\n"
                    "Ffynhonnell: https://learn.microsoft.com/en-us/minecraft/creator/commands/commands/gamerule?view=minecraft-bedrock-stable"
                )
            return (
                f"In Minecraft Bedrock, use this gamerule to change {effect}:\n\n"
                f"`/gamerule {rule} {value}`\n\n"
                f"To reverse it, use `/gamerule {rule} {opposite}`.\n\n"
                "Source: https://learn.microsoft.com/en-us/minecraft/creator/commands/commands/gamerule?view=minecraft-bedrock-stable"
            )
    return None
