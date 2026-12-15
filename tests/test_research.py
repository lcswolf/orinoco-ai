"""Tests for the configured SearXNG client and search route."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app
from orinoco.research import routes as research_routes
from orinoco.research.searxng import SearchUnavailable, SearXNGClient
from orinoco.runtime_settings import reset_runtime_settings


def test_searxng_client_normalises_and_filters_results(monkeypatch) -> None:
    reset_runtime_settings()
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/search"
        assert request.url.params["format"] == "json"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "  Useful   result ", "url": "https://example.com/a", "content": "  A   summary  ", "publishedDate": "2026-12-03"},
                    {"title": "Unsafe", "url": "javascript:alert(1)", "content": "ignored"},
                    {"title": "Credentials", "url": "https://user:pass@example.com", "content": "ignored"},
                    {"title": "Loopback", "url": "http://127.0.0.1/admin", "content": "ignored"},
                    {"title": "Private network", "url": "http://192.168.1.10/", "content": "ignored"},
                    {"title": "Local hostname", "url": "http://printer.local/", "content": "ignored"},
                    {"title": "Reserved test domain", "url": "https://search.example.test/", "content": "ignored"},
                    {"title": "Invalid port", "url": "https://example.com:99999/", "content": "ignored"},
                    {"title": "Malformed IPv6", "url": "http://[not-an-ip/", "content": "ignored"},
                ]
            },
        )

    async def run() -> list[dict[str, str]]:
        client = SearXNGClient(
            base_url="http://searxng.internal",
            transport=httpx.MockTransport(handler),
        )
        try:
            return await client.search("  Orinoco   project ")
        finally:
            await client.aclose()

    results = asyncio.run(run())

    assert results == [
        {
            "title": "Useful result",
            "url": "https://example.com/a",
            "content": "A summary",
            "engine": "SearXNG",
            "published_date": "2026-12-03",
        }
    ]


def test_searxng_requires_configuration_and_admin_enablement(monkeypatch) -> None:
    reset_runtime_settings()
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "false")
    with pytest.raises(SearchUnavailable, match="disabled"):
        SearXNGClient(base_url="https://search.example")

    reset_runtime_settings()
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    reset_runtime_settings()
    with pytest.raises(SearchUnavailable, match="not been configured"):
        SearXNGClient(base_url="")


def test_search_route_requires_authentication_and_configured_service(tmp_path, monkeypatch) -> None:
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "false")
    reset_runtime_settings()
    initialise_database(database)
    create_user("researcher", "a-long-test-password-123", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        unauthenticated = client.get("/api/research/search?q=Orinoco")
        csrf = client.get("/api/auth/csrf").json()["csrf_token"]
        client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": csrf},
            json={"username": "researcher", "password": "a-long-test-password-123"},
        )
        disabled = client.get("/api/research/search?q=Orinoco")

    assert unauthenticated.status_code == 401
    assert disabled.status_code == 503



def test_authenticated_search_returns_sanitised_result_records(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    reset_runtime_settings()
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("researcher", "a-long-test-password-123", database_path=database)

    class FakeSearchClient:
        async def search(self, query: str) -> list[dict[str, str]]:
            assert query == "Orinoco private AI"
            return [{
                "title": "Orinoco guide",
                "url": "https://example.com/guide",
                "content": "A guide to self-hosted AI.",
                "engine": "SearXNG",
            }]

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(research_routes, "SearXNGClient", FakeSearchClient)

    with TestClient(app, base_url="https://testserver") as client:
        token = client.get("/api/auth/csrf").json()["csrf_token"]
        client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": token},
            json={"username": "researcher", "password": "a-long-test-password-123"},
        )
        response = client.get("/api/research/search?q=Orinoco%20private%20AI")

    assert response.status_code == 200
    assert response.json()["results"][0]["title"] == "Orinoco guide"



def test_explicit_search_redacts_private_values_before_sending_query(tmp_path, monkeypatch):
    database = tmp_path / "research-query-redaction.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    initialise_database(database)
    create_user("researchredaction", "a-long-test-password-123", database_path=database)
    reset_runtime_settings()
    captured = {}

    class FakeSearchClient:
        async def search(self, query: str) -> list[dict[str, str]]:
            captured["query"] = query
            return []

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(research_routes, "SearXNGClient", FakeSearchClient)
    try:
        with TestClient(app, base_url="https://testserver") as client:
            token = client.get("/api/auth/csrf").json()["csrf_token"]
            client.post(
                "/api/auth/login",
                headers={"X-CSRF-Token": token},
                json={
                    "username": "researchredaction",
                    "password": "a-long-test-password-123",
                },
            )
            response = client.get(
                "/api/research/search",
                params={
                    "q": "Minecraft Bedrock version 1.26.63.1 latest "
                    "token=private-secret-value 192.168.1.20 me@example.com"
                },
            )
        assert response.status_code == 200
        assert captured["query"] == "Minecraft Bedrock version 1.26.63.1 latest"
        assert response.json()["query"] == captured["query"]
    finally:
        reset_runtime_settings()


def test_searxng_fails_over_and_cools_down_failed_instance(monkeypatch) -> None:
    from orinoco.research import searxng

    reset_runtime_settings()
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    searxng._FAILED_UNTIL.clear()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "primary.example":
            return httpx.Response(503, json={"error": "temporarily unavailable"})
        return httpx.Response(
            200,
            json={"results": [{
                "title": "Fallback result",
                "url": "https://docs.example.org/game",
                "content": "Verified public documentation.",
            }]},
        )

    async def run() -> list[dict[str, str]]:
        client = SearXNGClient(
            base_url="https://primary.example,https://backup.example",
            transport=httpx.MockTransport(handler),
        )
        try:
            first = await client.search("Minecraft server version")
            second = await client.search("Minecraft server version")
            assert first == second
            return first
        finally:
            await client.aclose()

    try:
        results = asyncio.run(run())
        assert results[0]["title"] == "Fallback result"
        # The failed primary is skipped for the second query during its cooldown.
        assert calls == ["primary.example", "backup.example", "backup.example"]
        assert len(searxng._FAILED_UNTIL) == 1
        assert next(iter(searxng._FAILED_UNTIL)).endswith("primary.example")
    finally:
        searxng._FAILED_UNTIL.clear()


def test_searxng_rejects_invalid_member_of_instance_pool(monkeypatch) -> None:
    reset_runtime_settings()
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    with pytest.raises(SearchUnavailable, match="Each SearXNG URL"):
        SearXNGClient(base_url="https://primary.example,ftp://backup.example")
