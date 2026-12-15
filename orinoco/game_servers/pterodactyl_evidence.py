"""Convert sanitised Pterodactyl Egg metadata into workload evidence.

This adapter accepts only the small, allowlisted result returned by the
customer-scoped Client API Egg lookup. It performs no Panel requests and never
accepts raw API payloads, credentials, environment values or server content.
"""
from __future__ import annotations

import re
from datetime import datetime

from orinoco.game_servers.evidence import ServerEvidence

_EGG_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def evidence_from_pterodactyl_egg(
    egg: object,
    *,
    observed_at: datetime,
) -> tuple[ServerEvidence, ...]:
    """Return UUID/name facts from a verified customer-visible Egg, or no facts.

    The caller must obtain the mapping through the selected customer's
    authenticated Client API lookup. None means the Panel did not provide a
    verifiable Egg. Extra mapping fields are deliberately ignored.
    """
    if egg is None:
        return ()
    if not isinstance(egg, dict):
        raise TypeError("Pterodactyl Egg metadata must be a sanitised mapping.")

    egg_uuid = egg.get("uuid")
    egg_name = egg.get("name")
    if (
        not isinstance(egg_uuid, str)
        or not _EGG_UUID_RE.fullmatch(egg_uuid)
        or not isinstance(egg_name, str)
    ):
        return ()

    clean_name = re.sub(r"\\s+", " ", re.sub(r"[\\x00-\\x1f\\x7f]+", " ", egg_name)).strip()
    if not clean_name or len(clean_name) > 120:
        return ()

    return (
        ServerEvidence(
            kind="egg_uuid",
            value=egg_uuid.lower(),
            source="pterodactyl_egg",
            observed_at=observed_at,
            confidence=0.95,
        ),
        ServerEvidence(
            kind="egg_name",
            value=clean_name,
            source="pterodactyl_egg",
            observed_at=observed_at,
            confidence=0.95,
        ),
    )
