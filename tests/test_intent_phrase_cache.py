from __future__ import annotations

import pytest

from orinoco.intent_phrase_cache import (
    ApprovedIntentPhraseIndex,
    build_default_intent_phrase_index,
    normalise_intent_phrase,
)


def test_normalisation_is_case_and_punctuation_insensitive_and_keeps_welsh():
    assert normalise_intent_phrase("  IS my SERVER online?! ") == "is my server online"
    assert normalise_intent_phrase("Yw fy ngweinydd ar-lein?") == "yw fy ngweinydd ar lein"


def test_seeded_english_and_welsh_phrases_resolve_without_model():
    index = build_default_intent_phrase_index()
    assert index.lookup("IS MY SERVER ONLINE?", language="en").intent_id == "server_status"
    assert index.lookup("Gwiria statws fy ngweinydd", language="cy").intent_id == "server_status"
    assert index.lookup("who's playing", language="en").intent_id == "player_list"


def test_guild_alias_takes_precedence_but_never_leaks_to_another_guild():
    index = ApprovedIntentPhraseIndex(
        allowed_intents={"server_status", "player_list"}, schema_version="3"
    )
    index.add_approved("check my server", intent_id="server_status", language="en")
    index.add_approved(
        "check my server", intent_id="player_list", language="en", guild_id="123"
    )
    assert index.lookup("check my server", language="en", guild_id="123").intent_id == "player_list"
    assert index.lookup("check my server", language="en", guild_id="456").intent_id == "server_status"
    assert index.lookup("check my server", language="en").scope == "global"


def test_no_fuzzy_or_partial_matches():
    index = build_default_intent_phrase_index()
    assert index.lookup("is my server online please", language="en") is None
    assert index.lookup("server", language="en") is None


def test_unregistered_intents_and_conflicting_aliases_are_rejected():
    index = ApprovedIntentPhraseIndex(
        allowed_intents={"server_status", "player_list"}, schema_version="1"
    )
    with pytest.raises(ValueError):
        index.add_approved("restart my server", intent_id="restart_server", language="en")
    index.add_approved("check server", intent_id="server_status", language="en")
    with pytest.raises(ValueError):
        index.add_approved("check server", intent_id="player_list", language="en")


def test_index_is_bounded_and_rejects_invalid_scope():
    index = ApprovedIntentPhraseIndex(
        allowed_intents={"server_status"}, schema_version="1", max_entries=1
    )
    with pytest.raises(ValueError):
        index.add_approved("check server", intent_id="server_status", language="en", guild_id="not-a-snowflake")
    index.add_approved("check server", intent_id="server_status", language="en")
    with pytest.raises(OverflowError):
        index.add_approved("server status", intent_id="server_status", language="en")


def test_lookup_returns_no_execution_parameters_and_current_schema_version():
    index = build_default_intent_phrase_index(schema_version="2026-12")
    match = index.lookup("server status", language="en")
    assert match is not None
    assert match.parameters == ()
    assert match.schema_version == "2026-12"
    assert match.scope == "global"


def test_language_neutral_lookup_resolves_unique_aliases_and_rejects_ambiguity():
    index = ApprovedIntentPhraseIndex(
        allowed_intents={"server_status", "player_list"}, schema_version="1"
    )
    index.add_approved("check server", intent_id="server_status", language="en")
    assert index.lookup("check server").intent_id == "server_status"

    index.add_approved("check server", intent_id="player_list", language="cy")
    assert index.lookup("check server") is None
