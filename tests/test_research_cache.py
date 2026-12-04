"""Tests for conservative research intent and the shared public evidence cache."""
import sqlite3

from orinoco.research.cache import (\n    build_answer_cache_key,\n    get_cached_answer,\n    get_cached_results,\n    store_cached_answer,\n    store_cached_results,\n)
from orinoco.research.intent import build_public_research_query, should_research


def test_research_intent_detects_freshness_and_troubleshooting_requests():
    assert should_research("Is Minecraft Bedrock version 1.26.63.1 up to date?")
    assert should_research("What is the latest Pterodactyl release?")
    assert should_research("Can you check this error: ECONNRESET?")
    assert should_research("Please research this compatibility issue.")
    assert should_research("Can you search for current security advisories?")
    assert should_research("ordinary wording", explicitly_requested=True)


def test_research_intent_leaves_greetings_and_evergreen_questions_local():
    assert not should_research("Hello Orinoco")
    assert not should_research("How do I make a Minecraft crafting table?")
    assert not should_research("Explain what a reverse proxy is.")
    assert not should_research("Thanks, that helped.")


def test_public_query_removes_obvious_private_values_and_is_bounded():
    query = build_public_research_query(
        "Minecraft Bedrock 1.26.63.1 latest version; email me@example.com "
        "server 192.168.1.20 token=super-secret-value "
        "https://private.example/path?key=hidden"
    )
    assert "Minecraft Bedrock 1.26.63.1 latest version" in query
    assert "me@example.com" not in query
    assert "192.168.1.20" not in query
    assert "super-secret-value" not in query
    assert "private.example" not in query
    assert len(build_public_research_query("Minecraft " + "version " * 1000)) <= 300


def test_research_cache_reuses_similarly_worded_queries_without_storing_prompt(tmp_path):
    database = tmp_path / "research-cache.sqlite3"
    first_query = "Is Minecraft Bedrock version 1.26.63.1 latest?"
    similar_query = "Minecraft Bedrock 1.26.63.1 up to date?"
    results = [{
        "title": "Official release notes",
        "url": "https://example.com/releases",
        "content": "The release notes identify the current stable build.",
        "engine": "SearXNG",
    }]

    store_cached_results(
        first_query,
        results,
        database_path=database,
        ttl_seconds=3600,
        now=1000,
    )

    assert get_cached_results(similar_query, database_path=database, now=1200) == results
    with sqlite3.connect(database) as connection:
        stored = connection.execute(
            "SELECT cache_key, results_json FROM research_cache"
        ).fetchone()
    assert first_query not in stored[0]
    assert first_query not in stored[1]


def test_research_cache_expires_and_rejects_invalid_rows(tmp_path):
    database = tmp_path / "research-cache-expiry.sqlite3"
    results = [{
        "title": "Release",
        "url": "https://example.com/release",
        "content": "Release summary.",
        "engine": "SearXNG",
    }]
    store_cached_results(
        "latest public release",
        results,
        database_path=database,
        ttl_seconds=60,
        now=100,
    )
    assert get_cached_results(
        "latest public release",
        database_path=database,
        now=159,
    ) == results
    assert get_cached_results(
        "latest public release",
        database_path=database,
        now=160,
    ) is None



def test_answer_cache_is_bound_to_prompt_sources_and_model(tmp_path):
    database = tmp_path / "answer-cache.sqlite3"
    sources = [{
        "title": "Official release",
        "url": "https://example.com/release",
        "content": "Stable release information.",
        "engine": "SearXNG",
    }]
    key = build_answer_cache_key(
        "Is Minecraft Bedrock version 1.26.63.1 latest?",
        system_prompt="Reply in English.",
        sources=sources,
        model="qwen3:4b-instruct",
    )
    assert key == build_answer_cache_key(
        "Minecraft Bedrock version 1.26.63.1 up to date?",
        system_prompt="Reply in English.",
        sources=sources,
        model="qwen3:4b-instruct",
    )
    assert key != build_answer_cache_key(
        "Is Minecraft Bedrock version 1.26.63.1 latest?",
        system_prompt="Reply in Welsh.",
        sources=sources,
        model="qwen3:4b-instruct",
    )
    assert key != build_answer_cache_key(
        "Is Minecraft Bedrock version 1.26.63.1 latest?",
        system_prompt="Reply in English.",
        sources=sources,
        model="different-local-model",
    )

    store_cached_answer(
        key,
        "The latest verified release information is here.",
        database_path=database,
        ttl_seconds=600,
        now=100,
    )
    assert get_cached_answer(key, database_path=database, now=200) == (
        "The latest verified release information is here."
    )
    assert get_cached_answer(key, database_path=database, now=700) is None
