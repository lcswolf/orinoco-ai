"""Persistent operator-shared cache for approved public business website pages."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from orinoco.db import _database, get_database_path
from orinoco.research.webpage import FetchedPage, validate_url_syntax


_BUSINESS_PAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS business_website_pages (
    source_url TEXT PRIMARY KEY,
    site_origin TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    fetched_at TEXT NOT NULL
)
"""
_BUSINESS_SYNC_SCHEMA = """
CREATE TABLE IF NOT EXISTS business_website_sync (
    site_origin TEXT PRIMARY KEY,
    last_attempt_at TEXT NOT NULL,
    last_success_at TEXT,
    pages_indexed INTEGER NOT NULL DEFAULT 0,
    failed_pages INTEGER NOT NULL DEFAULT 0,
    truncated INTEGER NOT NULL DEFAULT 0,
    complete INTEGER NOT NULL DEFAULT 0,
    last_error_code TEXT
)
"""
_STOPWORDS = {
    "about", "are", "can", "could", "does", "for", "from", "have", "how",
    "into", "is", "our", "please", "that", "the", "their", "this", "what",
    "when", "where", "which", "with", "you", "your",
    "ac", "am", "ar", "chi", "dan", "dros", "eich", "ein", "fy", "gyda",
    "i", "mae", "o", "os", "rhwng", "sut", "yn", "yr", "y",
}


def _site_origin(url: str) -> str:
    scheme, host, port = validate_url_syntax(url)
    if scheme != "https":
        raise ValueError("Business website pages must use HTTPS.")
    return f"https://{host}" + (f":{port}" if port != 443 else "")


def _site_key(url: str) -> str:
    origin = _site_origin(url)
    parsed = urlsplit(url)
    path = parsed.path.rstrip("/") or "/"
    return origin + path


def store_business_website_pages(
    root_url: str,
    pages: list[FetchedPage],
    *,
    complete: bool,
    failed_pages: int = 0,
    truncated: bool = False,
    database_path: Path | None = None,
) -> dict[str, object]:
    """Atomically upsert a crawl; replace the single configured site only after a complete crawl."""
    if not pages or len(pages) > 20:
        raise ValueError("The business website crawl must contain between 1 and 20 pages.")
    origin = _site_origin(root_url)
    site_key = _site_key(root_url)
    now = datetime.now(UTC).isoformat()
    db_path = database_path or get_database_path()
    with _database(db_path) as connection:
        connection.execute(_BUSINESS_PAGE_SCHEMA)
        connection.execute(_BUSINESS_SYNC_SCHEMA)
        if complete:
            connection.execute("DELETE FROM business_website_pages")
            connection.execute(
                "DELETE FROM business_website_sync WHERE site_origin != ?",
                (site_key,),
            )
        for page in pages:
            if _site_origin(page.url) != origin:
                raise ValueError("A business website page is outside the configured site origin.")
            content = page.text[:16000]
            connection.execute(
                """
                INSERT INTO business_website_pages
                    (source_url, site_origin, title, content, content_hash, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_url) DO UPDATE SET
                    site_origin = excluded.site_origin,
                    title = excluded.title,
                    content = excluded.content,
                    content_hash = excluded.content_hash,
                    fetched_at = excluded.fetched_at
                """,
                (
                    page.url[:2048],
                    site_key,
                    page.title[:240],
                    content,
                    hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    now,
                ),
            )
        connection.execute(
            """
            INSERT INTO business_website_sync
                (site_origin, last_attempt_at, last_success_at, pages_indexed,
                 failed_pages, truncated, complete, last_error_code)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
            ON CONFLICT(site_origin) DO UPDATE SET
                last_attempt_at = excluded.last_attempt_at,
                last_success_at = CASE
                    WHEN excluded.complete = 1 THEN excluded.last_success_at
                    ELSE business_website_sync.last_success_at
                END,
                pages_indexed = excluded.pages_indexed,
                failed_pages = excluded.failed_pages,
                truncated = excluded.truncated,
                complete = excluded.complete,
                last_error_code = NULL
            """,
            (
                site_key,
                now,
                now if complete else None,
                len(pages),
                max(0, int(failed_pages)),
                int(bool(truncated)),
                int(bool(complete)),
            ),
        )
        count = connection.execute(
            "SELECT COUNT(*) FROM business_website_pages WHERE site_origin = ?",
            (site_key,),
        ).fetchone()[0]
        success_row = connection.execute(
            "SELECT last_success_at FROM business_website_sync WHERE site_origin = ?",
            (site_key,),
        ).fetchone()
    return {
        "site_origin": origin,
        "site_key": site_key,
        "pages_indexed": len(pages),
        "stored_pages": int(count),
        "failed_pages": max(0, int(failed_pages)),
        "truncated": bool(truncated),
        "complete": bool(complete),
        "last_success_at": success_row["last_success_at"] if success_row else None,
    }


def record_business_website_failure(
    root_url: str,
    error_code: str,
    *,
    database_path: Path | None = None,
) -> None:
    """Record a bounded failure code without storing remote error bodies or secrets."""
    origin = _site_key(root_url)
    now = datetime.now(UTC).isoformat()
    allowed_codes = {"website_sync_failed", "robots_disallowed", "fetch_failed"}
    safe_code = error_code if error_code in allowed_codes else "website_sync_failed"
    with _database(database_path or get_database_path()) as connection:
        connection.execute(_BUSINESS_SYNC_SCHEMA)
        connection.execute(
            """
            INSERT INTO business_website_sync
                (site_origin, last_attempt_at, pages_indexed, failed_pages,
                 truncated, complete, last_error_code)
            VALUES (?, ?, 0, 1, 0, 0, ?)
            ON CONFLICT(site_origin) DO UPDATE SET
                last_attempt_at = excluded.last_attempt_at,
                failed_pages = 1,
                truncated = 0,
                complete = 0,
                last_error_code = excluded.last_error_code
            """,
            (origin, now, safe_code),
        )


def get_business_website_status(
    root_url: str,
    *,
    database_path: Path | None = None,
) -> dict[str, object]:
    """Return sync metadata only; never return indexed page content."""
    origin = _site_key(root_url)
    with _database(database_path or get_database_path()) as connection:
        connection.execute(_BUSINESS_SYNC_SCHEMA)
        connection.execute(_BUSINESS_PAGE_SCHEMA)
        row = connection.execute(
            """
            SELECT last_attempt_at, last_success_at, pages_indexed, failed_pages,
                   truncated, complete, last_error_code
            FROM business_website_sync WHERE site_origin = ?
            """,
            (origin,),
        ).fetchone()
        count = connection.execute(
            "SELECT COUNT(*) FROM business_website_pages WHERE site_origin = ?",
            (origin,),
        ).fetchone()[0]
    if row is None:
        return {
            "configured": True,
            "indexed_pages": int(count),
            "last_attempt_at": None,
            "last_success_at": None,
            "last_error_code": None,
        }
    return {
        "configured": True,
        "indexed_pages": int(count),
        "last_attempt_at": row["last_attempt_at"],
        "last_success_at": row["last_success_at"],
        "pages_indexed": int(row["pages_indexed"]),
        "failed_pages": int(row["failed_pages"]),
        "truncated": bool(row["truncated"]),
        "complete": bool(row["complete"]),
        "last_error_code": row["last_error_code"],
    }


def search_business_website_pages(
    query: str,
    *,
    website_url: str,
    limit: int = 4,
    database_path: Path | None = None,
) -> list[dict[str, str]]:
    """Return a few locally ranked operator-owned public website excerpts."""
    terms = [
        token for token in re.findall(r"[^\W_]{2,}", query.casefold())
        if token not in _STOPWORDS
    ]
    terms = list(dict.fromkeys(terms))[:12]
    if not terms:
        return []
    origin = _site_key(website_url)
    with _database(database_path or get_database_path()) as connection:
        connection.execute(_BUSINESS_PAGE_SCHEMA)
        rows = connection.execute(
            """
            SELECT source_url, title, content, fetched_at
            FROM business_website_pages
            WHERE site_origin = ?
            ORDER BY fetched_at DESC
            LIMIT 100
            """,
            (origin,),
        ).fetchall()

    ranked: list[tuple[int, str, str, str, str]] = []
    for row in rows:
        title = str(row["title"])
        content = str(row["content"])
        title_folded = title.casefold()
        content_folded = content.casefold()
        score = sum(title_folded.count(term) * 4 + content_folded.count(term) for term in terms)
        if score <= 0:
            continue
        first_match = min(
            (content_folded.find(term) for term in terms if content_folded.find(term) >= 0),
            default=0,
        )
        start = max(0, first_match - 300)
        excerpt = content[start:start + 1400].strip()
        ranked.append((score, title, str(row["source_url"]), excerpt, str(row["fetched_at"])))
    ranked.sort(key=lambda item: (-item[0], item[1].casefold()))
    return [
        {
            "title": title[:240],
            "url": url[:2048],
            "content": excerpt[:1400],
            "fetched_at": fetched_at,
        }
        for _score, title, url, excerpt, fetched_at in ranked[:max(1, min(limit, 6))]
    ]



_BUSINESS_CATALOGUE_SCHEMA = """
CREATE TABLE IF NOT EXISTS business_catalogue_cache (
    catalogue_key TEXT PRIMARY KEY,
    fetched_at TEXT NOT NULL,
    products_json TEXT NOT NULL,
    product_count INTEGER NOT NULL
)
"""


def _catalogue_key(base_url: str) -> str:
    parsed = urlsplit(base_url.strip().rstrip("/"))
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("The configured WHMCS URL is invalid.") from None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or port not in {None, 443}
    ):
        raise ValueError("The configured WHMCS URL must be a public HTTPS base URL.")
    host = parsed.hostname.casefold()
    path = parsed.path.rstrip("/")
    return f"https://{host}{path}"


def store_business_catalogue(
    base_url: str,
    products: list[dict[str, object]],
    *,
    database_path: Path | None = None,
) -> dict[str, object]:
    """Store a bounded, operator-shared public WHMCS catalogue snapshot."""
    if not isinstance(products, list) or len(products) > 500:
        raise ValueError("The WHMCS catalogue exceeds the supported product limit of 500.")
    catalogue_key = _catalogue_key(base_url)
    payload = json.dumps(products, ensure_ascii=False, separators=(",", ":"))
    if len(payload.encode("utf-8")) > 1024 * 1024:
        raise ValueError("The WHMCS catalogue exceeds the cache size limit.")
    fetched_at = datetime.now(UTC).isoformat()
    with _database(database_path or get_database_path()) as connection:
        connection.execute(_BUSINESS_CATALOGUE_SCHEMA)
        connection.execute(
            """
            INSERT INTO business_catalogue_cache
                (catalogue_key, fetched_at, products_json, product_count)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(catalogue_key) DO UPDATE SET
                fetched_at = excluded.fetched_at,
                products_json = excluded.products_json,
                product_count = excluded.product_count
            """,
            (catalogue_key, fetched_at, payload, len(products)),
        )
    return {
        "catalogue_key": catalogue_key,
        "fetched_at": fetched_at,
        "product_count": len(products),
    }


def get_business_catalogue(
    base_url: str,
    *,
    max_age_seconds: int,
    database_path: Path | None = None,
) -> dict[str, object] | None:
    """Return only a fresh public catalogue snapshot; never serve stale prices."""
    if not isinstance(max_age_seconds, int) or isinstance(max_age_seconds, bool):
        raise ValueError("Catalogue cache lifetime must be an integer.")
    ttl = max(60, min(max_age_seconds, 1800))
    catalogue_key = _catalogue_key(base_url)
    with _database(database_path or get_database_path()) as connection:
        connection.execute(_BUSINESS_CATALOGUE_SCHEMA)
        row = connection.execute(
            """
            SELECT fetched_at, products_json, product_count
            FROM business_catalogue_cache WHERE catalogue_key = ?
            """,
            (catalogue_key,),
        ).fetchone()
    if row is None:
        return None
    try:
        fetched_at = datetime.fromisoformat(str(row["fetched_at"]))
        if fetched_at.tzinfo is None:
            return None
        age = (datetime.now(UTC) - fetched_at.astimezone(UTC)).total_seconds()
        products = json.loads(str(row["products_json"]))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if age < 0 or age > ttl or not isinstance(products, list) or len(products) > 500:
        return None
    return {
        "fetched_at": fetched_at.astimezone(UTC).isoformat(),
        "product_count": int(row["product_count"]),
        "products": products,
    }


def get_business_catalogue_status(
    base_url: str,
    *,
    database_path: Path | None = None,
) -> dict[str, object]:
    """Return catalogue freshness metadata without exposing products or credentials."""
    catalogue_key = _catalogue_key(base_url)
    with _database(database_path or get_database_path()) as connection:
        connection.execute(_BUSINESS_CATALOGUE_SCHEMA)
        row = connection.execute(
            """
            SELECT fetched_at, product_count
            FROM business_catalogue_cache WHERE catalogue_key = ?
            """,
            (catalogue_key,),
        ).fetchone()
    return {
        "configured": True,
        "fetched_at": row["fetched_at"] if row else None,
        "product_count": int(row["product_count"]) if row else 0,
    }
