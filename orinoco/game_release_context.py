"""Shared, source-backed Minecraft release context for every chat transport."""

from __future__ import annotations

import logging
from pathlib import Path

from orinoco.bedrock_version_intelligence import (
    format_bedrock_release_summary,
    refresh_bedrock_release_intelligence,
)
from orinoco.chat.context import detect_message_language
from orinoco.game_version_intelligence import (
    format_java_release_summary,
    is_java_release_request,
    refresh_java_release_intelligence,
)

logger = logging.getLogger("orinoco.game_release_context")

_BEDROCK_RELEASE_INTENT_TERMS = (
    "latest", "current", "newest", "up to date", "up-to-date", "release",
    "fersiwn ddiweddaraf", "diweddaraf", "presennol", "rhyddhad diweddaraf",
)


def is_bedrock_release_request(message: str) -> bool:
    """Recognise Bedrock version questions regardless of word order."""
    text = " ".join(message.casefold().split())
    return "bedrock" in text and any(
        term in text for term in _BEDROCK_RELEASE_INTENT_TERMS
    )


async def build_minecraft_release_context(
    message: str, *, database_path: str | Path | None = None
) -> tuple[str | None, str | None]:
    """Return official Minecraft release evidence and strict answer guidance.

    This helper is transport-neutral: web chat, Discord and future integrations
    can use the same release services and their six-hour upstream caches.
    Stable releases remain distinct from snapshots/previews, and Bedrock client
    versions remain distinct from dedicated-server package versions.
    """
    language = "cy" if detect_message_language(message) == "cy" else "en"

    if is_bedrock_release_request(message):
        try:
            data = await refresh_bedrock_release_intelligence(
                database_path=database_path
            )
        except Exception as exc:
            logger.warning(
                "Minecraft Bedrock release lookup unavailable (%s).",
                type(exc).__name__,
                extra={"event_code": "game_version.bedrock_lookup_failed"},
            )
            if language == "cy":
                return None, (
                    "Mae'r cwsmer yn gofyn am fersiwn Minecraft Bedrock gyfredol, "
                    "ond nid yw'r gwiriad rhyddhau swyddogol ar gael. Defnyddiwch dystiolaeth "
                    "Mojang swyddogol gyfredol o ymchwil gwe os yw ar gael yn y tro hwn; fel arall, "
                    "dywedwch na ellir gwirio'r fersiwn. Peidiwch â dyfalu na defnyddio cof y model. "
                    "Peidiwch â llenwi'r ateb â rhestrau cyffredinol o nodweddion neu enghreifftiau diweddaru."
                )
            return None, (
                "The customer asks for the current Minecraft Bedrock release, but "
                "the official release lookup is unavailable. Use current official Mojang "
                "evidence supplied by web research in this turn if available; otherwise say "
                "the version cannot be verified. Do not guess or use model memory as current evidence. "
                "Do not pad the answer with generic feature lists, speculative examples or unverified update claims."
            )

        reference = (
            "Verified official Minecraft Bedrock release metadata:\n"
            + format_bedrock_release_summary(data, language=language)
            + "\nSources: " + ", ".join(data["sources"])
            + ". Treat client release and dedicated-server package as separate versions."
        )
        guidance = (
            "A provider-verified Minecraft Bedrock release result is supplied. "
            "Use its exact published client release, preserve any hotfix/rollout "
            "caveat, and report a Bedrock Dedicated Server package only if its own "
            "official download link exposed a version. Never infer the server "
            "package version from the client version. State that no server update occurred."
        )
        return reference, guidance

    if not is_java_release_request(message):
        return None, None

    try:
        data = await refresh_java_release_intelligence(database_path=database_path)
    except Exception as exc:
        logger.warning(
            "Minecraft Java release lookup unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "game_version.java_lookup_failed"},
        )
        if language == "cy":
            return None, (
                "Mae'r cwsmer yn gofyn am fersiwn Minecraft Java gyfredol, "
                "ond nid yw'r gwiriad swyddogol ar gael. Defnyddiwch dystiolaeth Mojang "
                "swyddogol gyfredol o ymchwil gwe os yw ar gael yn y tro hwn; fel arall, "
                "dywedwch na ellir gwirio'r fersiwn. Peidiwch â dyfalu na defnyddio cof y model."
            )
        return None, (
            "The customer asks for the current Minecraft Java release, but the "
            "official release lookup is unavailable. Use current official Mojang "
            "evidence supplied by web research in this turn if available; otherwise say "
            "the version cannot be verified. Do not guess or use model memory as current evidence."

        )

    reference = (
        "Verified official Minecraft Java release metadata:\n"
        + format_java_release_summary(data, language=language)
        + "\nSources: " + ", ".join(data["sources"])
        + ". Treat these provider fields as authoritative."
    )
    guidance = (
        "A provider-verified Minecraft Java release result is supplied. Use its "
        "exact latest stable release, Paper stable-build fields, Purpur latest-build fields, Fabric Loader version, Forge promotion fields and NeoForge stable/prerelease fields, keep the "
        "snapshot separate from the stable release, and state that no server "
        "update occurred. Do not contradict it with model memory or invent "
        "release-candidate details not present in the supplied source data."
    )
    return reference, guidance
