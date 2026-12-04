"""End-to-end tests for automatic research shared by chat transports."""
from fastapi.testclient import TestClient

from orinoco.chat import routes as chat_routes
from orinoco.db import create_user, initialise_database
from orinoco.main import app
from orinoco.runtime_settings import reset_runtime_settings


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_freshness_question_automatically_researches_and_reuses_cache(tmp_path, monkeypatch):
    database = tmp_path / "automatic-research.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_RESEARCH_AUTO_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_RESEARCH_CACHE_ENABLED", "true")
    monkeypatch.setenv("AUTO_SAVE_MEMORIES", "false")
    initialise_database(database)
    create_user("researchuser", "a-long-test-password-123", database_path=database)

    search_calls = 0
    model_calls = 0

    class FakeSearchClient:
        async def search(self, query: str, *, limit: int = 5) -> list[dict[str, str]]:
            nonlocal search_calls
            search_calls += 1
            assert "Minecraft Bedrock" in query
            assert "1.26.63.1" in query
            assert limit == 5
            return [{
                "title": "Official Minecraft release information",
                "url": "https://example.com/minecraft/releases",
                "content": "The official release information lists stable versions.",
                "engine": "SearXNG",
            }]

        async def aclose(self) -> None:
            return None

    class FakeOllamaClient:
        async def chat(self, messages: list[dict[str, str]]) -> str:
            nonlocal model_calls
            model_calls += 1
            assert any("Web search results" in item["content"] for item in messages)
            return "I checked the available release information."

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(chat_routes, "SearXNGClient", FakeSearchClient)
    monkeypatch.setattr(chat_routes, "OllamaClient", FakeOllamaClient)
    reset_runtime_settings()
    try:
        with TestClient(app, base_url="https://testserver") as client:
            _sign_in(client, "researchuser", "a-long-test-password-123")
            first = client.post(
                "/api/chat",
                headers={"X-CSRF-Token": _csrf(client)},
                json={"message": "Is Minecraft Bedrock version 1.26.63.1 latest?"},
            )
            second = client.post(
                "/api/chat",
                headers={"X-CSRF-Token": _csrf(client)},
                json={"message": "Is Minecraft Bedrock version 1.26.63.1 up to date?"},
            )
        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json()["web_sources"][0]["url"] == "https://example.com/minecraft/releases"
        assert second.json()["web_sources"][0]["url"] == "https://example.com/minecraft/releases"
        assert search_calls == 1
        assert model_calls == 1
    finally:
        reset_runtime_settings()


def test_auto_research_disabled_does_not_claim_current_information(tmp_path, monkeypatch):
    from orinoco.chat.context import build_chat_context

    database = tmp_path / "research-disabled.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "false")
    monkeypatch.setenv("ORINOCO_RESEARCH_AUTO_SEARCH", "false")
    initialise_database(database)
    user = create_user("localonly", "a-long-test-password-456", database_path=database)
    reset_runtime_settings()
    try:
        import asyncio

        context = asyncio.run(build_chat_context(
            user_id=user.id,
            message="Is Minecraft Bedrock 1.26.63.1 up to date?",
            conversation_id=None,
            web_search=False,
            database_path=database,
        ))
        system_prompt = context.messages[0]["content"]
        assert "CURRENT INFORMATION LIMITATION" in system_prompt
        assert context.web_sources == []
    finally:
        reset_runtime_settings()



def test_private_integration_turn_does_not_trigger_public_auto_research_or_answer_cache(tmp_path, monkeypatch):
    import asyncio

    from orinoco.chat.context import build_chat_context

    database = tmp_path / "private-integration-research.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_RESEARCH_AUTO_SEARCH", "true")
    initialise_database(database)
    user = create_user("privateintegration", "a-long-test-password-789", database_path=database)

    class SearchMustNotRun:
        async def search(self, query: str, *, limit: int = 5):
            raise AssertionError("Private integration turns must not trigger automatic public search.")

        async def aclose(self):
            return None

    reset_runtime_settings()
    try:
        context = asyncio.run(build_chat_context(
            user_id=user.id,
            message="Why am I getting this latest server error?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            search_client_factory=SearchMustNotRun,
            additional_reference_sections=["Private customer server reference."],
        ))
        assert context.web_sources == []
        assert context.answer_cache_eligible is False
        assert "CURRENT INFORMATION LIMITATION" in context.messages[0]["content"]

        monkeypatch.setenv("ENABLE_WEB_SEARCH", "false")
        monkeypatch.setenv("ORINOCO_RESEARCH_AUTO_SEARCH", "false")
        reset_runtime_settings()
        private_text = asyncio.run(build_chat_context(
            user_id=user.id,
            message="Is my server at 192.168.1.20 up to date?",
            conversation_id=None,
            web_search=False,
            database_path=database,
        ))
        assert private_text.answer_cache_eligible is False
    finally:
        reset_runtime_settings()



def test_empty_research_results_do_not_claim_current_verification(tmp_path, monkeypatch):
    import asyncio

    from orinoco.chat.context import build_chat_context

    database = tmp_path / "empty-research.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_RESEARCH_AUTO_SEARCH", "true")
    initialise_database(database)
    user = create_user("emptyresearch", "a-long-test-password-987", database_path=database)

    class EmptySearchClient:
        async def search(self, query: str, *, limit: int = 5):
            return []

        async def aclose(self):
            return None

    reset_runtime_settings()
    try:
        context = asyncio.run(build_chat_context(
            user_id=user.id,
            message="What is the latest Pterodactyl release?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            search_client_factory=EmptySearchClient,
        ))
        assert context.web_sources == []
        assert "CURRENT INFORMATION LIMITATION" in context.messages[0]["content"]
    finally:
        reset_runtime_settings()



def test_chat_reuses_curated_topic_cache_for_different_question_wording(tmp_path, monkeypatch):
    import asyncio

    from orinoco.chat.context import build_chat_context
    from orinoco.research.cache import store_cached_results

    database = tmp_path / "topic-context-cache.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_RESEARCH_AUTO_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_RESEARCH_BACKGROUND_REFRESH_ENABLED", "true")
    monkeypatch.setenv("AUTO_SAVE_MEMORIES", "false")
    initialise_database(database)
    user = create_user("topiccacheuser", "a-long-test-password-987", database_path=database)
    reset_runtime_settings()
    sources = [{
        "title": "Official Bedrock stable release",
        "url": "https://example.com/bedrock",
        "content": "Stable release information.",
        "engine": "SearXNG",
    }]
    store_cached_results(
        "Minecraft Bedrock latest stable release",
        sources,
        database_path=database,
        ttl_seconds=6 * 60 * 60,
        namespace="topic:minecraft_bedrock",
    )

    class MustNotSearch:
        def __init__(self):
            raise AssertionError("Fresh curated topic evidence should avoid another web search.")

    try:
        context = asyncio.run(build_chat_context(
            user_id=user.id,
            message="Is Minecraft Bedrock version 1.26.63.1 up to date?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            search_client_factory=MustNotSearch,
        ))
        assert context.web_sources == sources
        assert "Official Bedrock stable release" in context.messages[0]["content"]
    finally:
        reset_runtime_settings()
