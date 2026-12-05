"""Tests for safe, bounded business website indexing."""

import asyncio

import pytest
from urllib.parse import urlsplit

from orinoco.business import website
from orinoco.research.webpage import FetchedPage, SafeFetchError


def _page(url, title, text, links=()):
    return FetchedPage(url=url, title=title, text=text, links=list(links))


def test_crawler_follows_only_public_same_origin_non_private_pages(monkeypatch):
    calls = []

    async def fake_fetch(url, *, minimum_text_chars=40, same_origin_as=None):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return _page(url, "", "User-agent: *\nDisallow: /private\nDisallow: /admin")
        if url.endswith("/sitemap.xml"):
            return _page(url, "", "<urlset>locations</urlset>", [
                "https://business.example.org/services/hosting",
                "https://business.example.org/private/customer-area",
            ])
        if url.rstrip("/") == "https://business.example.org":
            return _page(url, "Business home", "Welcome to our business and services website with useful information.", [
                "/services/hosting",
                "/about",
                "/support/knowledgebase",
                "/support/tickets",
                "/login",
                "/admin",
                "https://external.example/offsite",
                "/cart",
                "/private/customer-area",
            ])
        if url.endswith("/services/hosting"):
            return _page(url, "Hosting services", "Our hosting services include game server hosting and web hosting.")
        if url.endswith("/about"):
            return _page(url, "About us", "We are a hosting company offering reliable services.")
        if url.endswith("/support/knowledgebase"):
            return _page(url, "Support knowledge base", "Public setup guides and troubleshooting documentation.")
        raise SafeFetchError("Not found")

    monkeypatch.setattr(website, "fetch_public_page", fake_fetch)
    result = asyncio.run(website.crawl_business_website("https://business.example.org"))

    indexed = {page.url for page in result.pages}
    assert indexed == {
        "https://business.example.org/",
        "https://business.example.org/services/hosting",
        "https://business.example.org/about",
        "https://business.example.org/support/knowledgebase",
    }
    assert not any("/login" in url or "/admin" in url or "/private" in url or "/cart" in url or "/support/tickets" in url for url in calls)
    assert not any("external.example" in url for url in calls)
    assert result.complete is True
    assert result.failed_pages == 0


def test_crawler_honours_page_limit_and_marks_partial_index(monkeypatch):
    async def fake_fetch(url, *, minimum_text_chars=40, same_origin_as=None):
        if url.endswith("/robots.txt"):
            return _page(url, "", "User-agent: *\nAllow: /")
        if url.endswith("/sitemap.xml"):
            return _page(url, "", "<urlset>locations</urlset>", [
                f"https://business.example.org/page-{index}" for index in range(1, 8)
            ])
        return _page(url, "Page", "This page contains enough public information to be indexed safely.")

    monkeypatch.setattr(website, "fetch_public_page", fake_fetch)
    result = asyncio.run(website.crawl_business_website(
        "https://business.example.org",
        max_pages=2,
    ))
    assert len(result.pages) == 2
    assert result.truncated is True
    assert result.complete is False


def test_crawler_requires_public_https_business_root():
    for url in (
        "http://business.example.org",
        "https://user:password@business.example.org",
        "https://business.example.org/?session=secret",
        "https://127.0.0.1",
        "https://business.example.org/admin",
        "https://business.example.org/private",
    ):
        with pytest.raises(website.BusinessWebsiteError):
            asyncio.run(website.crawl_business_website(url))


def test_crawler_stops_when_robots_blocks_home_page(monkeypatch):
    async def fake_fetch(url, *, minimum_text_chars=40, same_origin_as=None):
        if url.endswith("/robots.txt"):
            return _page(url, "", "User-agent: *\nDisallow: /")
        raise AssertionError("No page should be fetched when robots.txt disallows the home page.")

    monkeypatch.setattr(website, "fetch_public_page", fake_fetch)
    with pytest.raises(website.BusinessWebsiteError, match="robots.txt"):
        asyncio.run(website.crawl_business_website("https://business.example.org"))



def test_crawler_fails_closed_when_robots_rules_cannot_be_checked(monkeypatch):
    async def fake_fetch(url, *, minimum_text_chars=40, same_origin_as=None):
        raise SafeFetchError("The webpage could not be fetched safely.")

    monkeypatch.setattr(website, "fetch_public_page", fake_fetch)
    with pytest.raises(website.BusinessWebsiteError, match="robots.txt rules"):
        asyncio.run(website.crawl_business_website("https://business.example.org"))



def test_crawler_limits_link_depth(monkeypatch):
    calls = []

    async def fake_fetch(url, *, minimum_text_chars=40, same_origin_as=None):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return _page(url, "", "User-agent: *\\nAllow: /")
        if url.endswith("/sitemap.xml"):
            return _page(url, "", "<urlset></urlset>")
        path = urlsplit(url).path.strip("/")
        depth = int(path.removeprefix("level")) if path.startswith("level") else 0
        next_link = f"/level{depth + 1}" if depth < 5 else None
        links = [next_link] if next_link else []
        return _page(url, "Page", "This public page contains enough readable information for indexing.", links)

    monkeypatch.setattr(website, "fetch_public_page", fake_fetch)
    result = asyncio.run(website.crawl_business_website("https://business.example.org"))
    indexed_paths = {page.url.rsplit("/", 1)[-1] for page in result.pages}
    assert indexed_paths == {"", "level1", "level2", "level3"}
    assert not any(url.endswith("/level4") for url in calls)
    assert result.truncated is True


def test_crawler_respects_product_user_agent_robots_group(monkeypatch):
    async def fake_fetch(url, **kwargs):
        if url.endswith("/robots.txt"):
            return _page(
                url,
                "",
                "User-agent: Orinoco\\nDisallow: /",
            )
        raise AssertionError("The crawler must respect the Orinoco user-agent group.")

    monkeypatch.setattr(website, "fetch_public_page", fake_fetch)
    with pytest.raises(website.BusinessWebsiteError, match="robots.txt"):
        asyncio.run(website.crawl_business_website("https://example.com"))
