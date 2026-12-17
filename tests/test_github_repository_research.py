from __future__ import annotations

import asyncio
import json
from urllib.parse import urlsplit

import pytest

from orinoco.research import github_repository
from orinoco.research.webpage import FetchedPage, SafeFetchError


def _api_response(url: str) -> FetchedPage:
    if "/commits/" in url:
        return FetchedPage(url, "", json.dumps({"sha": "a" * 40}))
    return FetchedPage(url, "", json.dumps({"default_branch": "main"}))


def test_github_repository_reads_only_bounded_documentation_files(monkeypatch):
    calls = []

    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        calls.append((url, same_origin_as))
        if url.startswith("https://api.github.com/"):
            return _api_response(url)
        path = urlsplit(url).path
        path_parts = path.split("/")
        if len(path_parts) == 5 and path_parts[-1] == "README.md":
            return FetchedPage(url, "", "# Example\n\nUseful server setup documentation. " * 4)
        if path.endswith("/docs/CONFIGURATION.md"):
            return FetchedPage(url, "", "Configuration reference with supported settings. " * 4)
        raise SafeFetchError("The website returned HTTP 404.")

    monkeypatch.setattr(github_repository, "fetch_public_page", fake_fetch)
    pages, failed = asyncio.run(github_repository.research_github_repository(
        "https://github.com/example/game-server", max_pages=2
    ))

    commit = "a" * 40
    assert failed == 0
    assert [page.title for page in pages] == ["README.md", "docs/CONFIGURATION.md"]
    assert pages[0].url == f"https://github.com/example/game-server/blob/{commit}/README.md"
    assert pages[1].url.endswith(f"/blob/{commit}/docs/CONFIGURATION.md")
    assert calls[0][1] == "https://api.github.com/"
    assert calls[1][1] == "https://api.github.com/"
    assert all(origin == "https://raw.githubusercontent.com/" for _, origin in calls[2:])
    assert all(urlsplit(url).hostname == "raw.githubusercontent.com" for url, _ in calls[2:])
    assert all("/.github/" not in url and "/scripts/" not in url for url, _ in calls[2:])


def test_github_repository_page_budget_counts_found_documents(monkeypatch):
    calls = []

    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        calls.append(url)
        if url.startswith("https://api.github.com/"):
            if "/commits/" in url:
                return FetchedPage(url, "", json.dumps({"sha": "b" * 40}))
            return FetchedPage(url, "", json.dumps({"default_branch": "stable"}))
        if url.endswith("/README.rst"):
            return FetchedPage(url, "", "A readme document with enough text to be stored. " * 2)
        raise SafeFetchError("The website returned HTTP 404.")

    monkeypatch.setattr(github_repository, "fetch_public_page", fake_fetch)
    pages, failed = asyncio.run(github_repository.research_github_repository(
        "https://github.com/example/server", max_pages=1
    ))
    assert len(pages) == 1
    assert pages[0].title == "README.rst"
    assert pages[0].url.endswith("/blob/" + "b" * 40 + "/README.rst")
    assert failed == 0
    assert any(url.endswith("/README.rst") for url in calls)
    assert not any(url.endswith("/docs/README.md") for url in calls)


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/example/server",
        "https://github.com/example",
        "https://github.com/example/server/tree/main",
        "https://github.com/example/server?tab=readme",
        "https://user:password@github.com/example/server",
        "https://github.com/../server",
        "https://attacker.example/example/server",
    ],
)
def test_github_repository_rejects_noncanonical_repository_urls(url):
    with pytest.raises(SafeFetchError, match="repository URL"):
        github_repository._repository_parts(url)


def test_github_repository_rejects_unsafe_default_branch(monkeypatch):
    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        if "/commits/" in url:
            return FetchedPage(url, "", json.dumps({"sha": "c" * 40}))
        return FetchedPage(url, "", json.dumps({"default_branch": "../attacker"}))

    monkeypatch.setattr(github_repository, "fetch_public_page", fake_fetch)
    with pytest.raises(SafeFetchError, match="default branch"):
        asyncio.run(github_repository.research_github_repository(
            "https://github.com/example/server"
        ))


def test_github_repository_requires_at_least_one_supported_document(monkeypatch):
    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        if "/commits/" in url:
            return FetchedPage(url, "", json.dumps({"sha": "d" * 40}))
        if url.startswith("https://api.github.com/"):
            return FetchedPage(url, "", json.dumps({"default_branch": "main"}))
        raise SafeFetchError("The website returned HTTP 404.")

    monkeypatch.setattr(github_repository, "fetch_public_page", fake_fetch)
    with pytest.raises(SafeFetchError, match="No supported README"):
        asyncio.run(github_repository.research_github_repository(
            "https://github.com/example/server"
        ))


def test_github_repository_enforces_page_budget():
    with pytest.raises(ValueError, match="page budget"):
        asyncio.run(github_repository.research_github_repository(
            "https://github.com/example/server", max_pages=251
        ))
