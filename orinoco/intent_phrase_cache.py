"""Approved, deterministic phrase-to-intent mappings.

This index is deliberately exact-match only. It never executes handlers, extracts
identifiers, or makes authorization decisions; callers must validate the returned
intent through the normal capability registry and permission checks.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


_SUPPORTED_LANGUAGES = frozenset({"en", "cy", "any"})
_MAX_PHRASE_LENGTH = 160


def normalise_intent_phrase(value: str) -> str:
    """Normalise wording conservatively while preserving Welsh characters."""
    if not isinstance(value, str):
        raise TypeError("phrase must be text")
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


@dataclass(frozen=True)
class IntentPhraseMatch:
    """A safe intent candidate; parameters are intentionally not inferred here."""

    intent_id: str
    language: str
    scope: str
    schema_version: str
    parameters: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class _PhraseEntry:
    phrase: str
    intent_id: str
    language: str
    guild_id: str | None


class ApprovedIntentPhraseIndex:
    """Bounded index of explicitly approved phrase aliases."""

    def __init__(
        self,
        *,
        allowed_intents: set[str] | frozenset[str],
        schema_version: str,
        max_entries: int = 512,
    ) -> None:
        if not schema_version or len(schema_version) > 64:
            raise ValueError("schema_version must be 1-64 characters")
        if max_entries < 1 or max_entries > 10_000:
            raise ValueError("max_entries must be between 1 and 10000")
        self._allowed_intents = frozenset(allowed_intents)
        if not self._allowed_intents or any(
            not isinstance(item, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", item)
            for item in self._allowed_intents
        ):
            raise ValueError("allowed_intents must contain valid stable intent IDs")
        self._schema_version = schema_version
        self._max_entries = max_entries
        self._entries: dict[tuple[str | None, str, str], _PhraseEntry] = {}

    @property
    def size(self) -> int:
        return len(self._entries)

    def add_approved(
        self,
        phrase: str,
        *,
        intent_id: str,
        language: str,
        guild_id: str | None = None,
    ) -> None:
        """Add a curated alias. Persistence/review belongs to the caller."""
        if intent_id not in self._allowed_intents:
            raise ValueError("intent_id is not registered")
        if language not in _SUPPORTED_LANGUAGES:
            raise ValueError("language must be en, cy or any")
        if guild_id is not None and (
            not isinstance(guild_id, str) or not re.fullmatch(r"[0-9]{1,24}", guild_id)
        ):
            raise ValueError("guild_id must be a Discord snowflake string")
        if not isinstance(phrase, str) or len(phrase) > _MAX_PHRASE_LENGTH:
            raise ValueError("phrase must be at most 160 characters")
        normalised = normalise_intent_phrase(phrase)
        if len(normalised) < 2:
            raise ValueError("phrase is too short after normalisation")
        key = (guild_id, language, normalised)
        existing = self._entries.get(key)
        entry = _PhraseEntry(normalised, intent_id, language, guild_id)
        if existing is not None:
            if existing.intent_id != intent_id:
                raise ValueError("phrase already maps to a different intent")
            return
        if len(self._entries) >= self._max_entries:
            raise OverflowError("approved phrase index is full")
        self._entries[key] = entry

    def lookup(
        self,
        phrase: str,
        *,
        language: str = "any",
        guild_id: str | None = None,
    ) -> IntentPhraseMatch | None:
        """Resolve an exact approved phrase, preferring this guild's aliases."""
        if language not in {"en", "cy", "any"}:
            language = "any"
        try:
            normalised = normalise_intent_phrase(phrase)
        except (TypeError, ValueError):
            return None
        if not normalised or len(normalised) > _MAX_PHRASE_LENGTH:
            return None

        scopes = (guild_id, None) if guild_id is not None else (None,)
        languages = (language, "any") if language != "any" else ("en", "cy", "any")
        for scope in scopes:
            matches = [
                self._entries[(scope, selected_language, normalised)]
                for selected_language in languages
                if (scope, selected_language, normalised) in self._entries
            ]
            if not matches:
                continue
            # Unknown language is safe only when every matching alias agrees.
            intent_ids = {entry.intent_id for entry in matches}
            if len(intent_ids) != 1:
                return None
            entry = matches[0]
            return IntentPhraseMatch(
                intent_id=entry.intent_id,
                language=entry.language,
                scope=f"guild:{scope}" if scope is not None else "global",
                schema_version=self._schema_version,
            )
        return None


def build_default_intent_phrase_index(
    *, schema_version: str = "1"
) -> ApprovedIntentPhraseIndex:
    """Create a small curated seed set for common read-only requests."""
    index = ApprovedIntentPhraseIndex(
        allowed_intents={"server_status", "player_list"},
        schema_version=schema_version,
    )
    for phrase in (
        "is my server online",
        "is the server online",
        "check if my server is online",
        "check my server status",
        "server status",
        "is my server up",
    ):
        index.add_approved(phrase, intent_id="server_status", language="en")
    for phrase in (
        "yw fy ngweinydd ar-lein",
        "a yw fy ngweinydd ar-lein",
        "gwiria statws fy ngweinydd",
    ):
        index.add_approved(phrase, intent_id="server_status", language="cy")
    for phrase in (
        "who is playing",
        "who's playing",
        "who is on my server",
        "show players",
        "player list",
    ):
        index.add_approved(phrase, intent_id="player_list", language="en")
    for phrase in (
        "pwy sy'n chwarae",
        "pwy sy'n chwarae ar fy ngweinydd",
        "dangos y chwaraewyr",
    ):
        index.add_approved(phrase, intent_id="player_list", language="cy")
    return index
