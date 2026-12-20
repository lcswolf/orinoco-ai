"""Customer-safe game hosting discovery backed by the cached installation catalogue."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from orinoco.egg_catalogue import get_catalogue_status

POPULAR_GAME_CHOICES = (
    "Minecraft (Java and Bedrock)",
    "Rust",
    "ARK: Survival Evolved / ARK: Survival Ascended",
    "Valheim",
    "Palworld",
    "Terraria",
    "Project Zomboid",
    "7 Days to Die",
    "Satisfactory",
    "Counter-Strike 2",
    "Garry's Mod",
    "V Rising",
)

_BROAD_INTENT = re.compile(
    r"\b(?:what|which|list|show)\b.{0,60}\b(?:games?|game servers?|servers?)\b"
    r"|\b(?:games?|game servers?)\b.{0,40}\b(?:available|support|host|offer|provide)\b"
    r"|\b(?:what can i host|what do you host|games you support)\b"
    r"|\b(?:pa gemau|pa weinyddion gemau|gemau ar gael|gweinyddion gemau)\b",
    re.IGNORECASE,
)
_GAME_QUESTION = re.compile(
    r"\b(?:do you support|can i host|can you host|is .{1,60} available|"
    r"have you got|do you have|can i get|setup|set up|install)\b",
    re.IGNORECASE,
)


def _normalise(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _catalogue_freshness(status: dict[str, object]) -> tuple[bool, str]:
    fetched_at = status.get("fetched_at")
    if status.get("status") != "current" or not isinstance(fetched_at, str):
        return False, "The cached installation catalogue is not currently verified."
    try:
        fetched = datetime.fromisoformat(fetched_at)
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=UTC)
    except ValueError:
        return False, "The cached installation catalogue has an invalid timestamp."
    if datetime.now(UTC) - fetched > timedelta(days=30):
        return False, "The cached installation catalogue is older than 30 days."
    return True, fetched.isoformat()


def build_game_availability_reference(message: str, *, database_path=None) -> str | None:
    """Return a public, non-customer-specific discovery reference when relevant.

    An upstream catalogue match is never described as a locally installed or
    commercially available product. Missing/stale cache data is never guessed.
    """
    if not isinstance(message, str) or not message.strip():
        return None

    broad = bool(_BROAD_INTENT.search(message))
    if not broad and not _GAME_QUESTION.search(message):
        return None

    status = get_catalogue_status(database_path=database_path)
    fresh, freshness = _catalogue_freshness(status)
    entries = status.get("entries", [])
    if not isinstance(entries, list):
        entries = []

    if broad:
        shortlist = ", ".join(POPULAR_GAME_CHOICES)
        catalogue_note = (
            f"The cached upstream installation catalogue was last checked {freshness} "
            f"and contains {len(entries)} entries."
            if fresh else freshness
        )
        return (
            "GAME HOSTING DISCOVERY (public, non-customer-specific reference): "
            "The customer is asking broadly about game hosting. Give a concise, friendly "
            "starting shortlist of popular options: "
            + shortlist
            + ". Make clear this is a discovery shortlist, not a promise that every title "
            "is already installed, tested, commercially listed or instantly deployable. "
            "Ask: 'Did you have a particular game in mind?' If they name one, check the "
            "current installation catalogue and research a safe compatible definition if "
            "it is not listed. "
            + catalogue_note
            + " Never expose raw catalogue records, repository scripts or admin-only metadata."
        )

    # Match only a meaningful named title, never infer a game from generic words.
    normalised_message = " " + _normalise(message) + " "
    matches: list[dict[str, object]] = []
    if fresh:
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            candidate = _normalise(name)
            ark_alias = candidate.startswith("ark ") and " ark " in normalised_message
            if (len(candidate) >= 4 and f" {candidate} " in normalised_message) or ark_alias:
                matches.append(entry)

    if matches:
        names = sorted({str(item["name"]) for item in matches})[:5]
        return (
            "GAME HOSTING DISCOVERY: The fresh cached upstream installation-definition "
            "catalogue contains a matching entry for "
            + ", ".join(names)
            + ". This confirms a compatible starting definition is available from the "
            "upstream catalogue. It does not confirm that the definition is already "
            "installed in the Cymru Hosting Game Panel, reviewed for this installation, "
            "tested, or commercially offered. Tell the customer that if it is not already "
            "in the Game Panel, an administrator can usually prepare it quickly after a "
            "brief compatibility and safety review. Do not promise an exact turnaround "
            "or imply it is ready before the administrator has approved it."
        )

    if not fresh:
        return (
            "GAME HOSTING DISCOVERY: The customer appears to be asking about a specific "
            "game, but the cached installation catalogue cannot currently be verified. "
            "Say that availability needs checking; do not guess or claim the game is "
            "unsupported. Offer to research it and have a suitable definition reviewed."
        )

    return (
        "GAME HOSTING DISCOVERY: No matching entry was found in the current cached "
        "upstream installation-definition catalogue for the named game. This does not "
        "prove that the game cannot be hosted. Explain that a suitable official or "
        "maintained community installation definition must be researched and reviewed "
        "before confirming setup availability. Never claim it is available now."
    )
