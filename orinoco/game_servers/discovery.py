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
    current = datetime.now(UTC)
    if fetched > current + timedelta(minutes=5):
        return False, "The cached installation catalogue timestamp is in the future."
    if current - fetched > timedelta(days=30):
        return False, "The cached installation catalogue is older than 30 days."
    return True, fetched.isoformat()


def format_broad_game_availability_reply(message: str) -> str | None:
    """Answer broad game-hosting discovery questions without spending model inference.

    The shortlist is exploratory only: it does not claim that every title is
    installed, reviewed, commercially offered or immediately deployable.
    """
    if not isinstance(message, str) or not message.strip() or not _BROAD_INTENT.search(message):
        return None
    welsh = bool(re.search(r"\b(?:pa|gemau|ar gael|gweinyddion)\b", message, re.IGNORECASE))
    shortlist = ", ".join(POPULAR_GAME_CHOICES)
    if welsh:
        return (
            "Gallwn edrych ar amrywiaeth o opsiynau gweinyddion gemau, gan gynnwys: "
            + shortlist
            + ". Rhestr gychwynnol yw hon yn unig; nid yw'n golygu bod pob gêm eisoes "
            "wedi'i gosod na'i chymeradwyo ar gyfer gosod ar unwaith. "
            "Byddwn yn gwirio'r opsiwn penodol cyn cadarnhau argaeledd. "
            "Oedd gêm benodol mewn golwg?"
        )
    return (
        "We can look at a range of game-server options, including: "
        + shortlist
        + ". This is a starting shortlist, not a promise that every title is already "
        "installed, reviewed or ready for immediate setup. We'll check the specific "
        "game before confirming availability. Did you have a particular game in mind?"
    )



async def build_game_availability_reference_with_panel(
    message: str, *, database_path=None
) -> str | None:
    """Check the live Panel inventory before treating an upstream source as available.

    This is a read-only Application API lookup. It never imports definitions or
    creates customer servers. If the Panel cannot be checked, retain the
    conservative cached-catalogue response rather than guessing.
    """
    if (
        not isinstance(message, str)
        or not message.strip()
        or _BROAD_INTENT.search(message)
        or not _GAME_QUESTION.search(message)
    ):
        return build_game_availability_reference(message, database_path=database_path)

    try:
        from orinoco.hosting.application_api import list_installed_eggs

        panel_inventory = await list_installed_eggs()
    except Exception:
        # A missing credential, unsupported Panel, timeout or provider failure
        # must not turn an unknown result into a positive availability claim.
        return build_game_availability_reference(message, database_path=database_path)

    if (
        not isinstance(panel_inventory, dict)
        or panel_inventory.get("panel_version_family") != "1.x"
        or not isinstance(panel_inventory.get("eggs"), list)
    ):
        return build_game_availability_reference(message, database_path=database_path)

    intent_words = {
        "can", "do", "you", "your", "we", "i", "is", "the", "a", "an",
        "support", "host", "hosting", "available", "have", "got", "get",
        "setup", "set", "up", "install", "installed", "game", "games",
        "server", "servers",
    }
    message_tokens = set(_normalise(message).split()) - intent_words
    installed_names: set[str] = set()
    for egg in panel_inventory["eggs"]:
        if not isinstance(egg, dict):
            continue
        name = egg.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        candidate_tokens = {
            token for token in _normalise(name).split()
            if len(token) >= 4 and token not in {"server", "dedicated", "game", "hosting"}
        }
        if candidate_tokens and candidate_tokens.intersection(message_tokens):
            installed_names.add(name.strip())

    if len(installed_names) == 1:
        installed_name = next(iter(installed_names))
        return (
            "GAME HOSTING DISCOVERY (internal guidance; do not mention internal "
            "Panel APIs or implementation terms): A fresh read-only check of the "
            "Cymru Hosting Game Panel confirms that a setup option named "
            + installed_name
            + " is already installed and selectable. You may tell the customer "
            "this game server setup is available. Do not imply that a customer "
            "server has been created, ordered or started; provisioning is a "
            "separate customer-authorised workflow."
        )

    return build_game_availability_reference(message, database_path=database_path)

def build_game_availability_reference(message: str, *, database_path=None) -> str | None:
    """Return a public, non-customer-specific discovery reference when relevant.

    An upstream catalogue match is never described as a locally installed or
    commercially available product. Missing/stale cache data is never guessed.
    """
    if not isinstance(message, str) or not message.strip():
        return None

    broad = bool(_BROAD_INTENT.search(message))
    welsh = bool(re.search(r"\b(?:pa|gemau|ar gael|gweinyddion)\b", message, re.IGNORECASE))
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
            "GAME HOSTING DISCOVERY (internal guidance; do not mention catalogues, "
            "installation definitions or internal terminology to customers): The customer "
            "is asking broadly about game hosting. Respond in the same language as the customer; "
            "for Welsh input, answer naturally in Welsh. Give a concise, friendly shortlist of "
            "popular games: "
            + shortlist
            + (". Then ask naturally in Welsh which game they have in mind." if welsh else ". Then ask: 'Did you have a particular game in mind?'")
            + " Do not imply every "
            "suggested game is already available for immediate setup; these suggestions "
            "are not a promise of availability. When they name a game, check the current "
            "approved availability information before answering. "
            + catalogue_note
            + " Never expose internal catalogue details, scripts or admin-only metadata."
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
            "GAME HOSTING DISCOVERY (internal guidance; never mention eggs, installation definitions, "
            "catalogues or Admin actions to customers): The official upstream catalogue lists a "
            "candidate source for "
            + ", ".join(names)
            + ". A catalogue listing alone does not prove the definition has been fetched, "
            "security-reviewed, approved, imported into the Cymru Hosting Game Panel, or tested. "
            "Treat this as 'source found; awaiting administrator review', not as available now. "
            "Do not claim 'yes, we host it', 'ready to set up' or promise availability. "
            "Explain that the team needs to review and confirm the setup option before the customer "
            "commits. Do not expose internal preparation steps or promise an exact turnaround."
        )

    if not fresh:
        return (
            "GAME HOSTING DISCOVERY (internal guidance; do not mention internal "
            "catalogues or installation definitions): The customer asked about a specific "
            "game, but its availability could not be verified right now. Do not guess or "
            "say it is unsupported. Explain that you will pass the request to the Cymru "
            "Hosting team to check and get back to them."
        )

    return (
        "GAME HOSTING DISCOVERY (internal guidance; do not mention eggs, definitions "
        "or catalogues to customers): No ready-to-use installation option is currently "
        "listed for this game. Do not tell the customer it is impossible to host. Say "
        "something like: 'I can't confirm that one as ready to set up just yet, but I can "
        "pass a request to our team to check whether we can add it for you.' Offer to "
        "escalate or record the request. Do not promise that it will be added."
    )
