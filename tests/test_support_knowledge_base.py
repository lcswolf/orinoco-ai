"""Tests for approved local support knowledge fast-path answers."""
from orinoco.game_knowledge.knowledge_base import (
    lookup_approved_answer,
    list_entries,
    mark_entry_verified,
    set_entry_state,
    normalize_question,
    retrieve_approved_context,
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


def test_chat_turn_uses_approved_knowledge_before_local_inference(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from orinoco.chat import turn as chat_turn
    from orinoco.chat.turn import run_chat_turn
    from orinoco.db import create_user, initialise_database

    database = tmp_path / "chat-knowledge.sqlite3"
    initialise_database(database)
    user = create_user("knowledge-user", "a-long-test-password-123", database_path=database)
    upsert_entry(
        "gamepanel.restart",
        question_variants=["How do I restart a game server using the panel?"],
        answer="Open the server and select Restart.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=database,
    )

    async def fake_context(**_kwargs):
        return SimpleNamespace(
            preferences={"language": "en", "auto_save_memories": True},
            answer_cache_eligible=False,
            web_sources=[],
            business_sources=[],
            history=[],
            messages=[{"role": "system", "content": "test"}],
        )

    monkeypatch.setattr(chat_turn, "build_chat_context", fake_context)
    monkeypatch.setattr(
        chat_turn, "get_active_identity",
        lambda **_kwargs: {"organisation": "Cymru Hosting"},
    )

    class UnexpectedClient:
        def __init__(self):
            raise AssertionError("Approved local knowledge must bypass inference")

    async def exercise():
        return await run_chat_turn(
            user_id=user.id,
            message="How do I restart a game server using the panel?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            client_factory=UnexpectedClient,
            lock=asyncio.Lock(),
        )

    result = asyncio.run(exercise())
    assert result.answer.startswith("Open the server and select Restart.")
    assert "https://docs.example.org/restart" in result.answer


def test_high_confidence_english_variant_uses_approved_knowledge_without_guessing(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
    )

    answer = lookup_approved_answer(
        "Could you restart the Minecraft server please?",
        language="en",
        database_path=db,
    )

    assert answer == "Use Restart in the Game Panel.\n\nSource: https://docs.example.org/restart"


def test_high_confidence_welsh_variant_matches_without_losing_diacritics(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    upsert_entry(
        "minecraft.restart.cy",
        question_variants=["Sut alla i ailgychwyn y gweinydd Minecraft?"],
        answer="Defnyddia Restart yn y Game Panel.",
        category="game_panel",
        language="cy",
        source_url="https://docs.example.org/cy/restart",
        approved=True,
        database_path=db,
    )

    answer = lookup_approved_answer(
        "Alla i ailgychwyn gweinydd Minecraft?",
        language="cy",
        database_path=db,
    )

    assert answer == "Defnyddia Restart yn y Game Panel.\n\nSource: https://docs.example.org/cy/restart"


def test_ambiguous_lexical_matches_fall_through_instead_of_choosing(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    for entry_id, game in (("minecraft", "Minecraft"), ("rust", "Rust")):
        upsert_entry(
            entry_id,
            question_variants=[f"How do I restart my {game} server?"],
            answer=f"Restart the {game} server from the Game Panel.",
            category="game_panel",
            language="en",
            source_url=f"https://docs.example.org/{game.lower()}/restart",
            approved=True,
            database_path=db,
        )

    assert lookup_approved_answer(
        "How do I restart the server game?",
        language="en",
        database_path=db,
    ) is None


def test_lookup_metrics_count_exact_lexical_and_miss_without_storing_questions(tmp_path):
    from orinoco.game_knowledge.knowledge_base import get_lookup_metrics

    db = tmp_path / "knowledge-metrics.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
        now=100,
    )
    assert lookup_approved_answer(
        "How do I restart my Minecraft server?", language="en", database_path=db, now=101
    )
    assert lookup_approved_answer(
        "Could you restart the Minecraft server please?", language="en", database_path=db, now=102
    )
    assert lookup_approved_answer(
        "My server is broken, can you restart it?", language="en", database_path=db, now=103
    ) is None

    metrics = get_lookup_metrics(database_path=db)
    assert metrics == {
        "exact_hits": 1,
        "lexical_hits": 1,
        "context_hits": 0,
        "misses": 1,
        "approved_answers_served": 2,
        "model_calls_avoided": 2,
        "total_lookups": 3,
        "updated_at": 103.0,
        "direct_lookup_timing_samples": 2,
        "direct_lookup_avg_ms": metrics["direct_lookup_avg_ms"],
        "direct_lookup_max_ms": metrics["direct_lookup_max_ms"],
    }
    assert metrics["direct_lookup_avg_ms"] >= 0
    assert metrics["direct_lookup_max_ms"] >= metrics["direct_lookup_avg_ms"]


def test_support_knowledge_metrics_schema_contains_only_aggregate_fields(tmp_path):
    import sqlite3

    db = tmp_path / "knowledge-metrics-schema.sqlite3"
    upsert_entry(
        "restart",
        question_variants=["How do I restart my game server?"],
        answer="Use the Game Panel restart control.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
    )
    lookup_approved_answer(
        "How do I restart my game server?", language="en", database_path=db
    )

    with sqlite3.connect(db) as connection:
        columns = [row[1] for row in connection.execute(
            "PRAGMA table_info(support_knowledge_metrics)"
        )]
        rows = connection.execute(
            "SELECT metric_key, count FROM support_knowledge_metrics"
        ).fetchall()
        timing_columns = [row[1] for row in connection.execute(
            "PRAGMA table_info(support_knowledge_fast_path_timing)"
        )]

    assert columns == ["metric_key", "count", "updated_at"]
    assert rows == [("exact_hit", 1)]
    assert timing_columns == [
        "metric_key", "sample_count", "total_duration_ms", "max_duration_ms", "updated_at"
    ]


def test_source_verification_is_cleared_when_entry_content_is_edited(tmp_path):
    from orinoco.game_knowledge.knowledge_base import list_entries, mark_entry_verified

    db = tmp_path / "knowledge-verification.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
        now=100,
    )
    assert mark_entry_verified("minecraft.restart", database_path=db, now=200) == 200
    assert list_entries(database_path=db)[0]["last_verified_at"] == 200

    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use the Restart control in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
        now=300,
    )
    assert list_entries(database_path=db)[0]["last_verified_at"] is None


def test_support_knowledge_verification_table_is_created_for_existing_store(tmp_path):
    import sqlite3

    db = tmp_path / "knowledge-existing.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
    )
    with sqlite3.connect(db) as connection:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
    assert "support_knowledge_verifications" in tables


def test_relevant_approved_passages_are_context_only_when_not_a_direct_match(tmp_path):
    db = tmp_path / "knowledge-context.sqlite3"
    upsert_entry(
        "restart.active",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Open Cymru Hosting Game Panel and select Restart.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        source_title="Game Panel restart guide",
        approved=True,
        database_path=db,
        now=100,
    )
    upsert_entry(
        "restart.pending",
        question_variants=["How do I restart Minecraft server with console?"],
        answer="Pending answer must not be retrieved.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/pending",
        approved=False,
        database_path=db,
        now=100,
    )
    upsert_entry(
        "restart.expired",
        question_variants=["How do I restart Minecraft server from panel?"],
        answer="Expired answer must not be retrieved.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/expired",
        approved=True,
        ttl_seconds=60,
        database_path=db,
        now=100,
    )
    upsert_entry(
        "restart.disabled",
        question_variants=["How do I restart Minecraft server remotely?"],
        answer="Disabled answer must not be retrieved.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/disabled",
        approved=True,
        enabled=False,
        database_path=db,
        now=100,
    )

    question = "I need to restart my Minecraft server through the control panel today please"
    assert lookup_approved_answer(question, language="en", database_path=db, now=200) is None
    passages = retrieve_approved_context(question, language="en", database_path=db, now=200)

    assert [item["entry_id"] for item in passages] == ["restart.active"]
    assert passages[0]["source_url"] == "https://docs.example.org/restart"
    assert passages[0]["score"] < 0.92


def test_welsh_approved_knowledge_can_be_retrieved_as_context(tmp_path):
    db = tmp_path / "knowledge-context-welsh.sqlite3"
    upsert_entry(
        "minecraft.ailgychwyn",
        question_variants=["Sut mae ailgychwyn fy ngweinydd Minecraft?"],
        answer="Agorwch Banel Gêm Cymru Hosting a dewiswch Ailgychwyn.",
        category="game_panel",
        language="cy",
        source_url="https://docs.example.org/cy/restart",
        approved=True,
        database_path=db,
    )

    passages = retrieve_approved_context(
        "Rwyf eisiau ailgychwyn gweinydd Minecraft trwy'r panel heddiw",
        language="cy",
        database_path=db,
    )

    assert len(passages) == 1
    assert passages[0]["language"] == "cy"



def test_context_only_retrieval_is_not_counted_as_a_model_call_avoided(tmp_path):
    from orinoco.game_knowledge.knowledge_base import (
        get_lookup_metrics,
        resolve_approved_knowledge,
    )

    db = tmp_path / "knowledge-context-metrics.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
        now=100,
    )

    exact_answer, exact_context = resolve_approved_knowledge(
        "How do I restart my Minecraft server?",
        language="en",
        database_path=db,
        now=101,
        allow_direct=False,
    )
    lexical_answer, lexical_context = resolve_approved_knowledge(
        "Could you restart the Minecraft server please?",
        language="en",
        database_path=db,
        now=102,
        allow_direct=False,
    )

    assert exact_answer is None and len(exact_context) == 1
    assert lexical_answer is None and len(lexical_context) == 1
    metrics = get_lookup_metrics(database_path=db)
    assert metrics["exact_hits"] == 0
    assert metrics["lexical_hits"] == 0
    assert metrics["context_hits"] == 2
    assert metrics["approved_answers_served"] == 0
    assert metrics["model_calls_avoided"] == 0
    assert metrics["total_lookups"] == 2


def test_context_retrieval_does_not_inflate_direct_hit_counters(tmp_path):
    from orinoco.game_knowledge.knowledge_base import (
        get_lookup_metrics,
        resolve_approved_knowledge,
    )

    db = tmp_path / "knowledge-context-direct-metrics.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
    )

    answer, passages = resolve_approved_knowledge(
        "How do I restart my Minecraft server?",
        language="en",
        database_path=db,
        allow_direct=True,
    )
    assert answer and passages == []
    context_answer, context = resolve_approved_knowledge(
        "How do I restart my Minecraft server?",
        language="en",
        database_path=db,
        allow_direct=False,
    )
    assert context_answer is None and len(context) == 1

    metrics = get_lookup_metrics(database_path=db)
    assert metrics["exact_hits"] == 1
    assert metrics["context_hits"] == 1
    assert metrics["approved_answers_served"] == 1
    assert metrics["model_calls_avoided"] == 1
    assert metrics["total_lookups"] == 2


def test_legacy_knowledge_metrics_schema_migrates_without_losing_counts(tmp_path):
    import sqlite3
    from orinoco.game_knowledge.knowledge_base import get_lookup_metrics

    db = tmp_path / "knowledge-metrics-legacy.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute(
            """CREATE TABLE support_knowledge_metrics (
                metric_key TEXT PRIMARY KEY CHECK (
                    metric_key IN ('exact_hit', 'lexical_hit', 'miss')
                ),
                count INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
                updated_at REAL NOT NULL
            )"""
        )
        connection.executemany(
            "INSERT INTO support_knowledge_metrics(metric_key, count, updated_at) VALUES (?, ?, ?)",
            [("exact_hit", 4, 10), ("lexical_hit", 3, 11), ("miss", 2, 12)],
        )

    metrics = get_lookup_metrics(database_path=db)
    assert metrics["exact_hits"] == 4
    assert metrics["lexical_hits"] == 3
    assert metrics["context_hits"] == 0
    assert metrics["misses"] == 2
    assert metrics["model_calls_avoided"] == 7
    assert metrics["total_lookups"] == 9

    with sqlite3.connect(db) as connection:
        schema = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='support_knowledge_metrics'"
        ).fetchone()[0]
    assert "context_hit" in schema


def test_unavailable_knowledge_storage_falls_through_without_blocking_chat(tmp_path):
    from orinoco.game_knowledge.knowledge_base import (
        get_lookup_metrics,
        retrieve_approved_context,
    )

    unavailable_db = tmp_path / "missing-parent" / "knowledge.sqlite3"
    assert lookup_approved_answer(
        "How do I restart my Minecraft server?",
        language="en",
        database_path=unavailable_db,
    ) is None
    assert retrieve_approved_context(
        "How do I restart my Minecraft server?",
        language="en",
        database_path=unavailable_db,
    ) == []
    assert get_lookup_metrics(database_path=unavailable_db) == {
        "exact_hits": 0,
        "lexical_hits": 0,
        "context_hits": 0,
        "misses": 0,
        "approved_answers_served": 0,
        "model_calls_avoided": 0,
        "total_lookups": 0,
        "updated_at": 0,
        "direct_lookup_timing_samples": 0,
        "direct_lookup_avg_ms": 0.0,
        "direct_lookup_max_ms": 0.0,
    }


def test_volatile_knowledge_requires_verification_and_expires_until_reverified(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    upsert_entry(
        "minecraft.latest_version",
        question_variants=["What is the latest Minecraft Java server version?"],
        answer="The latest version is 1.21.10.",
        category="game_versions",
        language="en",
        source_url="https://docs.example.org/minecraft-versions",
        approved=True,
        freshness_class="volatile",
        ttl_seconds=300,
        database_path=db,
        now=100,
    )

    question = "What is the latest Minecraft Java server version?"
    assert lookup_approved_answer(question, language="en", database_path=db, now=101) is None
    review = list_entries(database_path=db, status="review")
    assert len(review) == 1
    assert review[0]["review_needed"] is True
    assert review[0]["freshness_class"] == "volatile"

    assert mark_entry_verified("minecraft.latest_version", database_path=db, now=120) == 120
    assert lookup_approved_answer(question, language="en", database_path=db, now=121) is not None
    assert lookup_approved_answer(question, language="en", database_path=db, now=421) is None

    expired = list_entries(database_path=db, status="expired")
    assert len(expired) == 1
    assert expired[0]["stale"] is True
    assert expired[0]["review_needed"] is True

    assert mark_entry_verified("minecraft.latest_version", database_path=db, now=430) == 430
    assert lookup_approved_answer(question, language="en", database_path=db, now=431) is not None


def test_editing_volatile_knowledge_invalidates_verification_until_reviewed(tmp_path):
    db = tmp_path / "knowledge.sqlite3"
    args = dict(
        entry_id="rust.latest_version",
        question_variants=["What is the latest Rust server version?"],
        category="game_versions",
        language="en",
        source_url="https://docs.example.org/rust-versions",
        approved=True,
        freshness_class="volatile",
        ttl_seconds=600,
        database_path=db,
    )
    upsert_entry(answer="Rust version 1.2.", now=100, **args)
    mark_entry_verified("rust.latest_version", database_path=db, now=110)
    assert lookup_approved_answer(
        "What is the latest Rust server version?", language="en", database_path=db, now=111
    ) is not None

    upsert_entry(answer="Rust version 1.3.", now=120, **args)
    assert lookup_approved_answer(
        "What is the latest Rust server version?", language="en", database_path=db, now=121
    ) is None
    assert list_entries(database_path=db, status="review")[0]["review_needed"] is True
    mark_entry_verified("rust.latest_version", database_path=db, now=130)
    # Source verification and publication approval are separate administrator decisions.
    assert set_entry_state("rust.latest_version", approved=True, database_path=db) is True
    answer = lookup_approved_answer(
        "What is the latest Rust server version?", language="en", database_path=db, now=131
    )
    assert "1.3" in answer


def test_volatile_knowledge_requires_bounded_expiry(tmp_path):
    import pytest

    with pytest.raises(ValueError, match="Volatile knowledge requires"):
        upsert_entry(
            "rust.latest_version",
            question_variants=["What is the latest Rust server version?"],
            answer="Rust version 1.3.",
            category="game_versions",
            language="en",
            source_url="https://docs.example.org/rust-versions",
            approved=True,
            freshness_class="volatile",
            database_path=tmp_path / "knowledge.sqlite3",
            now=100,
        )


def test_legacy_knowledge_table_adds_freshness_columns_without_data_loss(tmp_path):
    import sqlite3

    db = tmp_path / "legacy-knowledge.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute(
            """CREATE TABLE support_knowledge_entries (
                entry_id TEXT PRIMARY KEY, category TEXT NOT NULL, language TEXT NOT NULL,
                answer TEXT NOT NULL, source_url TEXT NOT NULL, source_title TEXT NOT NULL,
                approved INTEGER NOT NULL, enabled INTEGER NOT NULL, expires_at REAL,
                updated_at REAL NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO support_knowledge_entries VALUES
            ('legacy.entry', 'support', 'en', 'Existing answer.', 'https://docs.example.org',
             'Legacy source', 1, 1, NULL, 100)"""
        )
    from orinoco.game_knowledge.knowledge_base import list_entries

    entries = list_entries(database_path=db)
    assert entries[0]["entry_id"] == "legacy.entry"
    assert entries[0]["freshness_class"] == "static"
    assert entries[0]["ttl_seconds"] is None


def test_volatile_knowledge_cannot_have_expiry_cleared(tmp_path):
    import pytest

    db = tmp_path / "knowledge.sqlite3"
    upsert_entry(
        "volatile.entry",
        question_variants=["What is the current Rust server version?"],
        answer="Rust version 1.3.",
        category="game_versions",
        language="en",
        source_url="https://docs.example.org/rust-versions",
        approved=True,
        freshness_class="volatile",
        ttl_seconds=600,
        database_path=db,
        now=100,
    )
    with pytest.raises(ValueError, match="Volatile knowledge requires"):
        upsert_entry(
            "volatile.entry",
            question_variants=["What is the current Rust server version?"],
            answer="Rust version 1.3.",
            category="game_versions",
            language="en",
            source_url="https://docs.example.org/rust-versions",
            approved=True,
            freshness_class="volatile",
            clear_expiry=True,
            database_path=db,
            now=120,
        )


def test_editing_approved_answer_requires_separate_reapproval(tmp_path):
    from orinoco.game_knowledge.knowledge_base import list_entries, set_entry_state

    db = tmp_path / "knowledge-reapproval.sqlite3"
    upsert_entry(
        "restart",
        question_variants=["How do I restart my game server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
        now=100,
    )
    assert list_entries(database_path=db)[0]["approved"] is True

    upsert_entry(
        "restart",
        question_variants=["How do I restart my game server?"],
        answer="Use the new Restart control in the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/restart",
        approved=True,
        database_path=db,
        now=200,
    )
    assert list_entries(database_path=db)[0]["approved"] is False
    assert lookup_approved_answer(
        "How do I restart my game server?", language="en", database_path=db, now=201
    ) is None

    assert set_entry_state("restart", approved=True, database_path=db) is True
    assert list_entries(database_path=db)[0]["approved"] is True
    assert lookup_approved_answer(
        "How do I restart my game server?", language="en", database_path=db, now=202
    ).startswith("Use the new Restart control")


def test_noop_save_preserves_approval_but_content_edit_cannot_approve_inline(tmp_path):
    from orinoco.game_knowledge.knowledge_base import list_entries

    db = tmp_path / "knowledge-noop-approval.sqlite3"
    payload = dict(
        entry_id="existing",
        question_variants=["How do I configure my server?"],
        answer="Use the Game Panel.",
        category="game_panel",
        language="en",
        source_url="https://docs.example.org/configure",
        approved=True,
        database_path=db,
    )
    upsert_entry(now=100, **payload)
    upsert_entry(now=110, **payload)
    assert list_entries(database_path=db)[0]["approved"] is True

    upsert_entry(answer="Use the updated Game Panel guide.", now=120, **{k:v for k,v in payload.items() if k != "answer"})
    assert list_entries(database_path=db)[0]["approved"] is False


def test_admin_search_matches_questions_answers_sources_and_is_case_insensitive(tmp_path):
    db = tmp_path / "knowledge-search.sqlite3"
    upsert_entry(
        "minecraft.restart",
        question_variants=["How do I restart my Minecraft server?"],
        answer="Use Restart in the Game Panel.",
        category="game_panel", language="en",
        source_url="https://docs.example.org/minecraft/restart",
        source_title="Minecraft restart guide", approved=True, database_path=db,
    )
    upsert_entry(
        "rust.plugins",
        question_variants=["How do I install Rust plugins?"],
        answer="Use the approved plugin guide.",
        category="rust", language="en",
        source_url="https://docs.example.org/rust/plugins",
        source_title="Rust plugin documentation", approved=True, database_path=db,
    )

    assert [item["entry_id"] for item in list_entries(database_path=db, search="MINECRAFT")] == ["minecraft.restart"]
    assert [item["entry_id"] for item in list_entries(database_path=db, search="approved plugin guide")] == ["rust.plugins"]
    assert [item["entry_id"] for item in list_entries(database_path=db, search="install Rust plugins")] == ["rust.plugins"]
    assert list_entries(database_path=db, search="no matching content") == []


def test_admin_search_rejects_overlong_query(tmp_path):
    import pytest
    with pytest.raises(ValueError, match="120 characters or fewer"):
        list_entries(database_path=tmp_path / "knowledge-search.sqlite3", search="x" * 121)


def test_noop_save_preserves_volatile_source_verification(tmp_path):
    db = tmp_path / "knowledge-noop-verification.sqlite3"
    payload = dict(
        entry_id="minecraft.latest",
        question_variants=["What is the latest Minecraft version?"],
        answer="Minecraft version 1.2.",
        category="game_versions",
        language="en",
        source_url="https://docs.example.org/minecraft",
        source_title="Official Minecraft release notes",
        approved=True,
        freshness_class="volatile",
        ttl_seconds=600,
        database_path=db,
    )
    upsert_entry(now=100, **payload)
    mark_entry_verified("minecraft.latest", database_path=db, now=110)
    upsert_entry(now=120, **payload)
    entry = list_entries(database_path=db)[0]
    assert entry["approved"] is True
    assert entry["last_verified_at"] == 110
    assert lookup_approved_answer(
        "What is the latest Minecraft version?", language="en", database_path=db, now=121
    ) is not None


def test_changing_knowledge_freshness_class_requires_reapproval_and_verification(tmp_path):
    db = tmp_path / "knowledge-freshness-change.sqlite3"
    upsert_entry(
        "minecraft.latest",
        question_variants=["What is the latest Minecraft version?"],
        answer="Minecraft version 1.2.",
        category="game_versions",
        language="en",
        source_url="https://docs.example.org/minecraft",
        approved=True,
        freshness_class="volatile",
        ttl_seconds=600,
        database_path=db,
        now=100,
    )
    mark_entry_verified("minecraft.latest", database_path=db, now=110)
    upsert_entry(
        "minecraft.latest",
        question_variants=["What is the latest Minecraft version?"],
        answer="Minecraft version 1.2.",
        category="game_versions",
        language="en",
        source_url="https://docs.example.org/minecraft",
        approved=True,
        freshness_class="static",
        database_path=db,
        now=120,
    )
    entry = list_entries(database_path=db)[0]
    assert entry["approved"] is False
    assert entry["last_verified_at"] is None


def test_bilingual_entry_serves_approved_exact_variants_in_both_languages(tmp_path):
    db = tmp_path / "knowledge-bilingual.sqlite3"
    upsert_entry(
        "game_panel.restart.both",
        question_variants=[
            "How do I restart my game server?",
            "Sut alla i ailgychwyn fy ngweinydd?",
        ],
        answer="Use the Restart control in the Game Panel. / Defnyddia'r rheolydd Restart yn y Game Panel.",
        category="game_panel",
        language="both",
        source_url="https://docs.example.org/game-panel/restart",
        approved=True,
        database_path=db,
    )

    english = lookup_approved_answer(
        "How do I restart my game server?", language="en", database_path=db
    )
    welsh = lookup_approved_answer(
        "Sut alla i ailgychwyn fy ngweinydd?", language="cy", database_path=db
    )

    assert english is not None and english.startswith("Use the Restart control")
    assert welsh is not None and welsh.startswith("Use the Restart control")
    assert "https://docs.example.org/game-panel/restart" in english
    assert "https://docs.example.org/game-panel/restart" in welsh


def test_welsh_english_code_switched_question_matches_welsh_approved_variant(tmp_path):
    db = tmp_path / "knowledge-code-switch.sqlite3"
    upsert_entry(
        "game_panel.restart.cy",
        question_variants=["Sut alla i restart fy Minecraft server?"],
        answer="Defnyddia Restart yn y Game Panel.",
        category="game_panel",
        language="cy",
        source_url="https://docs.example.org/cy/restart",
        approved=True,
        database_path=db,
    )

    answer = lookup_approved_answer(
        "Alla i restart Minecraft server?", language="cy", database_path=db
    )

    assert answer == (
        "Defnyddia Restart yn y Game Panel.\n\n"
        "Source: https://docs.example.org/cy/restart"
    )


def test_changing_volatile_review_interval_requires_source_reverification(tmp_path):
    db = tmp_path / "knowledge-ttl-change.sqlite3"
    payload = dict(
        entry_id="minecraft.latest",
        question_variants=["What is the latest Minecraft version?"],
        answer="Minecraft version 1.2.",
        category="game_versions",
        language="en",
        source_url="https://docs.example.org/minecraft",
        source_title="Official Minecraft release notes",
        approved=True,
        freshness_class="volatile",
        ttl_seconds=600,
        database_path=db,
    )
    upsert_entry(now=100, **payload)
    mark_entry_verified("minecraft.latest", database_path=db, now=110)
    assert lookup_approved_answer(
        "What is the latest Minecraft version?", language="en", database_path=db, now=111
    ) is not None

    upsert_entry(now=120, **{**payload, "ttl_seconds": 3600})
    entry = list_entries(database_path=db)[0]
    assert entry["approved"] is True
    assert entry["last_verified_at"] is None
    assert entry["review_needed"] is True
    assert lookup_approved_answer(
        "What is the latest Minecraft version?", language="en", database_path=db, now=121
    ) is None

    mark_entry_verified("minecraft.latest", database_path=db, now=130)
    assert lookup_approved_answer(
        "What is the latest Minecraft version?", language="en", database_path=db, now=131
    ) is not None
