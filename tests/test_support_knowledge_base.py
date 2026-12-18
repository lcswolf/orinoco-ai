"""Tests for approved local support knowledge fast-path answers."""
from orinoco.game_knowledge.knowledge_base import (
    lookup_approved_answer,
    normalize_question,
    upsert_entry,
)


def test_normalization_handles_punctuation_case_and_welsh_diacritics():
    assert normalize_question("  Sut MAE newid yr amser? ") == "sut mae newid yr amser"
    assert normalize_question("DŴR a Tŷ") == "dŵr a tŷ"


def test_approved_exact_match_returns_answer_without_guessing(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?", "Restart Minecraft server"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
        now=100,
    )
    answer = lookup_approved_answer(
        "HOW do I restart my Minecraft server!!!",
        language="en",
        database_path=db,
        now=101,
    )
    assert answer == "Use Restart in the Game Panel.\n\nSource: https://docs.example.org/restart"


def test_unapproved_disabled_expired_and_wrong_language_entries_are_not_returned(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    common = dict(
        answer="Use the approved support instructions.",
        category="game_panel",
        language="cy",
        source_url="https://docs.example.org/restart",
        database_path=db,
        now=100,
    )
    upsert_entry("pending", question_variants=["Pending restart question"], approved=False, **common)
    assert lookup_approved_answer("Pending restart question", language="cy", database_path=db, now=101) is None
    upsert_entry("disabled", question_variants=["Disabled restart question"], approved=True, enabled=False, **common)
    assert lookup_approved_answer("Disabled restart question", language="cy", database_path=db, now=101) is None
    upsert_entry("expired", question_variants=["Expired restart question"], approved=True, enabled=True, ttl_seconds=60, **common)
    assert lookup_approved_answer("Expired restart question", language="cy", database_path=db, now=161) is None
    upsert_entry("welsh-only", question_variants=["Welsh only restart question"], approved=True, enabled=True, **common)
    assert lookup_approved_answer("Welsh only restart question", language="en", database_path=db, now=101) is None


def test_unknown_or_approximate_question_falls_through(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    upsert_entry(
        "restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
    )
    assert lookup_approved_answer("My server is broken, can you restart it?", language="en", database_path=db) is None


def test_invalid_sources_and_unbounded_values_are_rejected(tmp_path):
    import pytest

    db = tmp_path / "knowledge.sqlite3"
    with pytest.raises(ValueError):
        upsert_entry(
            "bad",
            question_variants=["question"],
            answer="answer",
            category="support",
            language="en",
            source_url="http://insecure.example.org",
            approved=True,
            database_path=db,
        )
    with pytest.raises(ValueError):
        upsert_entry(
            "bad",
            question_variants=["question"],
            answer="answer",
            category="support",
            language="en",
            source_url="https://docs.example.org",
            ttl_seconds=1,
            approved=True,
            database_path=db,
        )
