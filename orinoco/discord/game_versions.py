"""Safe, source-backed game release context for ordinary Discord chat."""

from __future__ import annotations

import logging
from pathlib import Path

from orinoco.chat.context import detect_message_language
from orinoco.bedrock_version_intelligence import (
    format_bedrock_release_summary,
    refresh_bedrock_release_intelligence,
)
from orinoco.game_version_intelligence import (
    format_java_release_summary,
    is_java_release_request,
    refresh_java_release_intelligence,
)

logger = logging.getLogger("orinoco.discord.game_versions")

_BEDROCK_RELEASE_TERMS = (
    "latest version", "current version", "newest version", "latest release",
    "current release", "newest release", "what version is", "which version is",
    "latest bedrock", "current bedrock", "newest bedrock",
    "latest minecraft bedrock", "current minecraft bedrock",
    "newest minecraft bedrock",
    "fersiwn ddiweddaraf", "fersiwn presennol", "fersiwn newydd",
    "rhyddhad diweddaraf", "pa fersiwn", "diweddaraf",
)


def is_bedrock_release_request(message: str) -> bool:
    """Recognise explicit current/latest Bedrock version questions."""
    text = " ".join(message.casefold().split())
    return "bedrock" in text and any(term in text for term in _BEDROCK_RELEASE_TERMS)


async def build_discord_game_version_context(
    message: str, *, database_path: str | Path | None = None
) -> tuple[str | None, str | None]:
    """Return source-backed release context for an explicit current-version question.

    Java and Bedrock use separate official sources and separate cache entries.
    Client release versions are never used as a substitute for dedicated-server packages.
    """
    if is_bedrock_release_request(message):
        try:
            data = await refresh_bedrock_release_intelligence(database_path=database_path)
        except Exception as exc:
            logger.warning(
                "Discord Minecraft Bedrock release lookup unavailable (%s).",
                type(exc).__name__,
                extra={"event_code": "discord.bedrock_version_lookup_failed"},
            )
            if detect_message_language(message) == "cy":
                return None, (
                    "Mae'r cwsmer yn gofyn am fersiwn Minecraft Bedrock gyfredol, "
                    "ond nid yw'r ffynhonnell swyddogol ar gael. Peidiwch â dyfalu "
                    "na defnyddio cof y model; dywedwch na ellir gwirio'r fersiwn ar hyn o bryd."
                )
            return None, (
                "The customer asks for the current Minecraft Bedrock release, but "
                "the official release lookup is unavailable. Do not guess or use "
                "model memory as current evidence; say the version cannot be verified."
            )

        language = "cy" if detect_message_language(message) == "cy" else "en"
        reference = (
            "Verified official Minecraft Bedrock release metadata:\\n"
            + format_bedrock_release_summary(data, language=language)
            + "\\nSources: "
            + ", ".join(data["sources"])
            + ". Treat client release and dedicated-server package as separate versions. "
            "Do not claim a server update."
        )
        guidance = (
            "A provider-verified Minecraft Bedrock release result is supplied. Use "
            "its exact published client release, preserve the hotfix/rollout caveat, "
            "and report the Bedrock Dedicated Server package only if its own official "
            "download link exposed a version. Never infer the server package version "
            "from the client version. State that no server update occurred."
        )
        return reference, guidance

    if not is_java_release_request(message):
        return None, None

    try:
        data = await refresh_java_release_intelligence(database_path=database_path)
    except Exception as exc:
        logger.warning(
            "Discord Minecraft Java release lookup unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "discord.game_version_lookup_failed"},
        )
        return None, (
            "The customer asks for the current Minecraft Java release, but the "
            "verified release lookup is unavailable. Do not guess or use model "
            "memory as current evidence; say you cannot verify the latest release."
        )

    language = "cy" if detect_message_language(message) == "cy" else "en"
    reference = (
        "Verified upstream Minecraft Java release metadata:\n"
        + format_java_release_summary(data, language=language)
        + "\nSources: "
        + ", ".join(data["sources"])
        + ". Treat these provider fields as authoritative. Do not substitute "
        "model-memory versions, invent Bedrock information, or claim a server update."
    )
    guidance = (
        "A provider-verified Minecraft Java release result is supplied. Use its exact "
        "stable release and Paper stable-build fields, keep snapshots separate, and "
        "state that no server update occurred. Do not contradict it with model memory "
        "or invent Bedrock information."
    )
    return reference, guidance
