from __future__ import annotations

import asyncio
from threading import Event

from fastapi.testclient import TestClient
from orinoco.db import initialise_database
from orinoco.main import app
from orinoco.resources import ResourceProfile
from orinoco.research.cache import get_cached_results
from orinoco.research.refresh import (
    enabled_refresh_topics,
    has_low_priority_headroom,
    run_refresh_cycle,
)
from orinoco.research.topics import ResearchTopic, research_topic_for_message
from orinoco.runtime_settings import reset_runtime_settings


def test_research_topic_classifier_maps_common_version_questions():
    assert research_topic_for_message("Is Minecraft Bedrock version 1.26.63.1 up to date?") == "minecraft_bedrock"
    assert research_topic_for_message("What is the latest Minecraft Java release?") == "minecraft_java"
    assert research_topic_for_message("Is Pterodactyl Wings on the latest release?") == "pterodactyl_wings"
    assert research_topic_for_message("What is the latest Pterodactyl Panel version?") == "pterodactyl_panel"
    assert research_topic_for_message("Check the latest Pterodactyl security advisory") == "security_advisories"
    assert research_topic_for_message("Why is my game server crashing?") is None


def test_background_refresh_is_admin_controlled(tmp_path, monkeypatch):
    database = tmp_path / "refresh-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "false")
    monkeypatch.setenv("ORINOCO_RESEARCH_BACKGROUND_REFRESH_ENABLED", "true")
    initialise_database(database)
    reset_runtime_settings()
    try:
        assert enabled_refresh_topics() == ()
        monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
        reset_runtime_settings()
        topics = enabled_refresh_topics()
        assert {topic.key for topic in topics} >= {
            "minecraft_bedrock",
            "minecraft_java",
            "pterodactyl_panel",
            "pterodactyl_wings",
            "security_advisories",
        }
        assert "minecraft_plugins" not in {topic.key for topic in topics}
        assert "minecraft_mods" not in {topic.key for topic in topics}
    finally:
        reset_runtime_settings()


def test_refresh_cycle_warms_curated_topic_cache(tmp_path, monkeypatch):
    database = tmp_path / "refresh-cache.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    reset_runtime_settings()
    topic = ResearchTopic(
        "minecraft_bedrock",
        "research.refresh_minecraft_bedrock",
        "Minecraft Bedrock latest stable release",
    )
    captured = {"query": None, "closed": False}

    class FakeSearchClient:
        async def search(self, query: str, *, limit: int = 5):
            captured["query"] = query
            assert limit == 5
            return [{
                "title": "Official Bedrock release",
                "url": "https://example.com/bedrock",
                "content": "Stable release information.",
                "engine": "SearXNG",
            }]

        async def aclose(self):
            captured["closed"] = True

    async def priority_check():
        return True

    try:
        completed = asyncio.run(run_refresh_cycle(
            database_path=database,
            search_client_factory=FakeSearchClient,
            priority_check=priority_check,
            delay_seconds=0,
            topics=(topic,),
        ))
        assert completed is True
        assert captured == {"query": topic.query, "closed": True}
        cached = get_cached_results(
            "Is Minecraft Bedrock version 1.26.63.1 up to date?",
            database_path=database,
            max_age_seconds=6 * 60 * 60,
            namespace="topic:minecraft_bedrock",
        )
        assert cached and cached[0]["title"] == "Official Bedrock release"
    finally:
        reset_runtime_settings()


def test_refresh_cycle_defers_when_inference_is_busy(tmp_path, monkeypatch):
    database = tmp_path / "busy-refresh.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    reset_runtime_settings()
    topic = ResearchTopic(
        "minecraft_bedrock",
        "research.refresh_minecraft_bedrock",
        "Minecraft Bedrock latest stable release",
    )
    called = {"search": False}

    class MustNotSearch:
        def __init__(self):
            called["search"] = True

    async def busy():
        return False

    completed = asyncio.run(run_refresh_cycle(
        database_path=database,
        search_client_factory=MustNotSearch,
        priority_check=busy,
        delay_seconds=0,
        topics=(topic,),
    ))
    assert completed is False
    assert called["search"] is False
    reset_runtime_settings()


def test_low_priority_refresh_pauses_for_inference_and_memory_pressure(monkeypatch):
    import orinoco.research.refresh as refresh

    class Locked:
        def locked(self):
            return True

    monkeypatch.setattr(refresh, "generation_lock", Locked())
    assert asyncio.run(has_low_priority_headroom()) is False

    class Unlocked:
        def locked(self):
            return False

    monkeypatch.setattr(refresh, "generation_lock", Unlocked())
    monkeypatch.setattr(refresh, "generation_capacity", Unlocked())
    monkeypatch.setattr(
        refresh,
        "detect_resources",
        lambda: ResourceProfile(
            cpu_count=4,
            memory_limit_bytes=1024 * 1024 * 1024,
            memory_current_bytes=700 * 1024 * 1024,
        ),
    )
    assert asyncio.run(has_low_priority_headroom()) is False


def test_low_priority_refresh_pauses_under_high_cpu_pressure(monkeypatch):
    import orinoco.research.refresh as refresh

    class Unlocked:
        def locked(self):
            return False

    samples = iter((0.0, 1.0))
    monkeypatch.setattr(refresh, "generation_lock", Unlocked())
    monkeypatch.setattr(refresh, "generation_capacity", Unlocked())
    monkeypatch.setattr(
        refresh,
        "detect_resources",
        lambda: ResourceProfile(
            cpu_count=4,
            memory_limit_bytes=8 * 1024 * 1024 * 1024,
            memory_current_bytes=1024 * 1024 * 1024,
        ),
    )
    monkeypatch.setattr(refresh, "read_cpu_usage_seconds", lambda: next(samples))
    assert asyncio.run(has_low_priority_headroom()) is False



def test_application_starts_and_stops_refresh_task_only_when_enabled(tmp_path, monkeypatch):
    import orinoco.main as main_module
    import orinoco.research.refresh as refresh_module

    database = tmp_path / "refresh-lifecycle.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_RESEARCH_BACKGROUND_REFRESH_ENABLED", "true")
    initialise_database(database)
    reset_runtime_settings()
    started = Event()

    async def fake_refresh_loop():
        started.set()

    monkeypatch.setattr(refresh_module, "research_refresh_loop", fake_refresh_loop)
    try:
        with TestClient(app, base_url="https://testserver") as client:
            assert client.get("/healthz").status_code == 200
            assert main_module._research_refresh_task is not None
            assert started.wait(timeout=2)
        assert main_module._research_refresh_task is None
    finally:
        reset_runtime_settings()


def test_application_does_not_start_refresh_task_when_web_research_is_disabled(tmp_path, monkeypatch):
    import orinoco.main as main_module

    database = tmp_path / "refresh-disabled.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "false")
    monkeypatch.setenv("ORINOCO_RESEARCH_BACKGROUND_REFRESH_ENABLED", "true")
    initialise_database(database)
    reset_runtime_settings()
    try:
        with TestClient(app, base_url="https://testserver") as client:
            assert client.get("/healthz").status_code == 200
            assert main_module._research_refresh_task is None
    finally:
        reset_runtime_settings()
