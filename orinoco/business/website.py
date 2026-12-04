"""Bounded same-origin crawler for operator-owned public business websites."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from orinoco.research.webpage import FetchedPage, SafeFetchError, fetch_public_page, validate_url_syntax

MAX_BUSINESS_PAGES = 20
MAX_TOTAL_TEXT = 120_000
MAX_SITEMAPS = 3
MAX_LINK_DEPTH = 3
_BLOCKED_SEGMENTS = {
    "account", "admin", "api", "billing", "cart", "checkout", "clientarea",
    "internal", "invoice", "login", "logout", "order", "payment", "password",
    "private", "register", "staff",
    "ticket", "tickets", "submit-ticket", "support-ticket", "whmcs",
}
_BLOCKED_SUFFIXES = (
    ".css", ".csv", ".doc", ".docx", ".exe", ".gif", ".gz", ".ico", ".jpeg",
    ".jpg", ".js", ".json", ".mp3", ".mp4", ".pdf", ".png", ".ppt", ".pptx",
    ".rar", ".svg", ".tar", ".ttf", ".txt", ".webp", ".woff", ".woff2", ".zip",
)


class BusinessWebsiteError(ValueError):
    """Safe, administrator-displayable business website indexing error."""


@dataclass(frozen=True, slots=True)
class BusinessWebsiteCrawl:
    root_url: str
    pages: list[FetchedPage]
    failed_pages: int
    truncated: bool
    complete: bool


def _canonical_root(value: str) -> tuple[str, tuple[str, str, int]]:
    try:
        parsed = urlsplit(value.strip())
        origin = validate_url_syntax(value)
    except (ValueError, SafeFetchError):
        raise BusinessWebsiteError("Configure a valid public HTTPS business website URL.") from None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise BusinessWebsiteError("The business website must be a public HTTPS URL without credentials, query strings or fragments.")
    path = parsed.path.rstrip("/") or "/"
    root = urlunsplit(("https", parsed.netloc, path, "", ""))
    return root, origin


def _same_origin(url: str, origin: tuple[str, str, int]) -> bool:
    try:
        return validate_url_syntax(url) == origin and urlsplit(url).scheme == "https"
    except (ValueError, SafeFetchError):
        return False


def _allowed_page_url(raw_url: str, *, base_url: str, origin: tuple[str, str, int]) -> str | None:
    if not isinstance(raw_url, str) or not raw_url.strip() or len(raw_url) > 2048:
        return None
    candidate = urljoin(base_url.rstrip("/") + "/", raw_url.strip())
    try:
        parsed = urlsplit(candidate)
        if not _same_origin(candidate, origin):
            return None
    except ValueError:
        return None
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    path = unquote(parsed.path).casefold()
    segments = {segment for segment in path.split("/") if segment}
    if segments.intersection(_BLOCKED_SEGMENTS):
        return None
    if path.endswith(_BLOCKED_SUFFIXES) or path.endswith(".xml"):
        return None
    return urlunsplit(("https", parsed.netloc, parsed.path or "/", "", ""))


async def _read_robots(root_url: str) -> RobotFileParser | None:
    parsed = urlsplit(root_url)
    robots_url = urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
    try:
        page = await fetch_public_page(
            robots_url,
            minimum_text_chars=0,
            same_origin_as=root_url,
        )
    except SafeFetchError as exc:
        if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):
            return None
        raise BusinessWebsiteError(
            "Orinoco could not verify the website's robots.txt rules, so indexing was stopped."
        ) from None
    parser = RobotFileParser()
    parser.set_url(robots_url)
    parser.parse(page.text.splitlines())
    return parser


async def _sitemap_links(root_url: str, origin: tuple[str, str, int]) -> list[str]:
    parsed = urlsplit(root_url)
    sitemap_url = urlunsplit((parsed.scheme, parsed.netloc, "/sitemap.xml", "", ""))
    candidates: list[str] = []
    try:
        sitemap = await fetch_public_page(
            sitemap_url,
            minimum_text_chars=0,
            same_origin_as=root_url,
        )
        candidates.extend(sitemap.links)
        nested = [
            link for link in sitemap.links
            if isinstance(link, str) and link.casefold().endswith(".xml")
        ][:MAX_SITEMAPS - 1]
        for nested_url in nested:
            try:
                nested_page = await fetch_public_page(
                    nested_url,
                    minimum_text_chars=0,
                    same_origin_as=root_url,
                )
                candidates.extend(nested_page.links)
            except SafeFetchError:
                continue
    except SafeFetchError:
        return []
    return [
        url for item in candidates
        if (url := _allowed_page_url(item, base_url=root_url, origin=origin)) is not None
    ]


async def crawl_business_website(
    root_url: str,
    *,
    max_pages: int = MAX_BUSINESS_PAGES,
) -> BusinessWebsiteCrawl:
    """Index at most 20 readable pages from one public HTTPS origin."""
    root, origin = _canonical_root(root_url)
    if _allowed_page_url(root, base_url=root, origin=origin) is None:
        raise BusinessWebsiteError("The configured business website root points to an excluded private or administrative path.")
    page_limit = max(1, min(int(max_pages), MAX_BUSINESS_PAGES))
    robots = await _read_robots(root)
    if robots is not None and not robots.can_fetch("OrinocoBot", root):
        raise BusinessWebsiteError("The website's robots.txt does not allow Orinoco to index its home page.")

    root_page = await fetch_public_page(root, same_origin_as=root)
    if not _same_origin(root_page.url, origin):
        raise BusinessWebsiteError("The business website redirected outside its configured domain.")

    pages: list[FetchedPage] = [root_page]
    seen = {root_page.url}
    queue: list[tuple[str, int]] = []
    for candidate in await _sitemap_links(root, origin):
        if candidate not in seen and (robots is None or robots.can_fetch("OrinocoBot", candidate)):
            seen.add(candidate)
            queue.append((candidate, 1))
    for candidate in root_page.links:
        safe = _allowed_page_url(candidate, base_url=root_page.url, origin=origin)
        if safe and safe not in seen and (robots is None or robots.can_fetch("OrinocoBot", safe)):
            seen.add(safe)
            queue.append((safe, 1))

    failed_pages = 0
    depth_limited = False
    while queue and len(pages) < page_limit and sum(len(page.text) for page in pages) < MAX_TOTAL_TEXT:
        batch_size = min(2, page_limit - len(pages))
        batch = queue[:batch_size]
        del queue[:batch_size]

        async def fetch_one(url: str) -> FetchedPage | None:
            nonlocal failed_pages
            try:
                page = await fetch_public_page(url, same_origin_as=root)
            except SafeFetchError:
                failed_pages += 1
                return None
            if not _same_origin(page.url, origin):
                failed_pages += 1
                return None
            return page

        fetched = await asyncio.gather(*(fetch_one(url) for url, _depth in batch))
        for page, (_url, depth) in zip(fetched, batch):
            if page is None:
                continue
            remaining = MAX_TOTAL_TEXT - sum(len(item.text) for item in pages)
            if remaining <= 0:
                break
            if len(page.text) > remaining:
                page = FetchedPage(
                    url=page.url,
                    title=page.title,
                    text=page.text[:remaining],
                    links=[],
                )
            pages.append(page)
            for candidate in page.links:
                safe = _allowed_page_url(candidate, base_url=page.url, origin=origin)
                if not safe or safe in seen or (robots is not None and not robots.can_fetch("OrinocoBot", safe)):
                    continue
                if depth >= MAX_LINK_DEPTH:
                    depth_limited = True
                    continue
                seen.add(safe)
                queue.append((safe, depth + 1))
                if len(seen) >= page_limit * 5:
                    break

    truncated = bool(queue) or len(seen) > page_limit or depth_limited
    complete = failed_pages == 0 and not truncated
    return BusinessWebsiteCrawl(
        root_url=root,
        pages=pages,
        failed_pages=failed_pages,
        truncated=truncated,
        complete=complete,
    )
