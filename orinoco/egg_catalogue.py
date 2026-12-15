"""Safe, read-only monitor for the official Pterodactyl Egg catalogue."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx

from orinoco.db import _database, get_database_path

logger = logging.getLogger("orinoco.egg_catalogue")
FEED_URL = "https://eggs.pterodactyl.io/api/eggs.json"
MAX_FEED_BYTES = 8 * 1024 * 1024
MAX_ENTRIES = 1200
MAX_STRING = 2048
ALLOWED_DOWNLOAD_HOSTS = {"raw.githubusercontent.com"}
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")



class EggCatalogueError(ValueError):
    """Raised when the upstream catalogue cannot be accepted safely."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _validate_download_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > MAX_STRING:
        raise EggCatalogueError("Catalogue contains an invalid Egg download URL.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise EggCatalogueError("Catalogue contains an invalid Egg download URL.") from exc
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS
        or port not in {None, 443}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not parsed.path.startswith("/")
    ):
        raise EggCatalogueError("Catalogue contains an unapproved Egg download URL.")
    return value


def validate_catalogue(payload: object) -> list[dict[str, object]]:
    """Validate and normalize the bounded upstream catalogue without trusting its content."""
    if not isinstance(payload, list) or not 1 <= len(payload) <= MAX_ENTRIES:
        raise EggCatalogueError("Catalogue response has an unexpected structure or size.")
    normalized: list[dict[str, object]] = []
    seen: set[str] = set()
    for item in payload:
        if not isinstance(item, dict):
            raise EggCatalogueError("Catalogue contains an invalid entry.")
        raw_id = item.get("id")
        identifier = str(raw_id) if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) else ""
        name = item.get("name")
        category = item.get("category")
        repo = item.get("repo")
        file_path = item.get("filePath")
        if (
            not _ID_PATTERN.fullmatch(identifier)
            or identifier in seen
            or not isinstance(name, str)
            or not name.strip()
            or len(name) > 200
            or not isinstance(category, str)
            or not category.strip()
            or len(category) > 80
            or not isinstance(file_path, str)
            or not file_path
            or len(file_path) > 500
            or file_path.startswith("/")
            or any(part in {"", ".", ".."} for part in file_path.split("/"))
        ):
            raise EggCatalogueError("Catalogue contains an entry with invalid required fields.")
        repo_url = item.get("repo")
        if not isinstance(repo_url, str) or len(repo_url) > 300:
            raise EggCatalogueError("Catalogue contains an invalid repository URL.")
        try:
            parsed_repo = urlsplit(repo_url)
            repo_port = parsed_repo.port
        except ValueError as exc:
            raise EggCatalogueError("Catalogue contains an invalid repository URL.") from exc
        repo_parts = [part for part in parsed_repo.path.split("/") if part]
        if (
            parsed_repo.scheme != "https"
            or parsed_repo.hostname != "github.com"
            or repo_port not in {None, 443}
            or parsed_repo.username or parsed_repo.password
            or parsed_repo.query or parsed_repo.fragment
            or len(repo_parts) != 2
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part) for part in repo_parts)
        ):
            raise EggCatalogueError("Catalogue contains an unapproved repository URL.")
        download_url = _validate_download_url(item.get("downloadUrl"))
        description = item.get("description", "")
        last_updated = item.get("lastUpdated", "")
        upstream_hash = item.get("hash", "")
        if not isinstance(description, str) or len(description) > 2000:
            raise EggCatalogueError("Catalogue contains an invalid description.")
        if not isinstance(last_updated, str) or len(last_updated) > 80:
            raise EggCatalogueError("Catalogue contains an invalid update timestamp.")
        if not isinstance(upstream_hash, str) or len(upstream_hash) > 256:
            raise EggCatalogueError("Catalogue contains invalid hash metadata.")
        docker_images = item.get("dockerImages", {})
        if not isinstance(docker_images, dict) or len(docker_images) > 50:
            raise EggCatalogueError("Catalogue contains invalid Docker image metadata.")
        clean_images: dict[str, str] = {}
        for label, image in docker_images.items():
            if (
                not isinstance(label, str) or not label or len(label) > 120
                or not isinstance(image, str) or not image or len(image) > 500
            ):
                raise EggCatalogueError("Catalogue contains invalid Docker image metadata.")
            clean_images[label] = image
        normalized.append({
            "id": identifier,
            "name": name.strip(),
            "description": description,
            "category": category.strip(),
            "repo": repo,
            "filePath": file_path,
            "downloadUrl": download_url,
            "lastUpdated": last_updated,
            "hash": upstream_hash,
            "dockerImages": clean_images,
        })
        seen.add(identifier)
    return normalized


def _ensure_store(database_path=None) -> None:
    with _database(database_path or get_database_path()) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS egg_catalogue_cache (
                cache_key TEXT PRIMARY KEY CHECK (cache_key = 'official'),
                entries_json TEXT NOT NULL,
                feed_sha256 TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                last_checked_at TEXT NOT NULL,
                last_error_code TEXT
            )
            """
        )


def get_catalogue_status(*, database_path=None) -> dict[str, object]:
    _ensure_store(database_path)
    with _database(database_path or get_database_path()) as connection:
        row = connection.execute(
            "SELECT entries_json, feed_sha256, fetched_at, last_checked_at, last_error_code "
            "FROM egg_catalogue_cache WHERE cache_key='official'"
        ).fetchone()
    if row is None:
        return {
            "configured": True,
            "status": "not_checked",
            "entry_count": 0,
            "feed_sha256": None,
            "fetched_at": None,
            "last_checked_at": None,
            "last_error_code": None,
            "entries": [],
        }
    entries = json.loads(str(row["entries_json"]))
    return {
        "configured": True,
        "status": "stale" if row["last_error_code"] else "current",
        "entry_count": len(entries),
        "feed_sha256": str(row["feed_sha256"]),
        "fetched_at": str(row["fetched_at"]),
        "last_checked_at": str(row["last_checked_at"]),
        "last_error_code": row["last_error_code"],
        "entries": entries,
    }


async def refresh_catalogue(*, database_path=None) -> dict[str, object]:
    """Fetch and validate the fixed official feed; retain last-known-good data on every failure."""
    _ensure_store(database_path)
    started = time.perf_counter()
    try:
        timeout = httpx.Timeout(15.0, connect=5.0)
        async with httpx.AsyncClient(
            timeout=timeout,
            trust_env=False,
            follow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "Orinoco-Egg-Catalogue-Monitor/1.0"},
        ) as client:
            async with client.stream("GET", FEED_URL) as response:
                if response.status_code != 200:
                    raise EggCatalogueError("Official catalogue returned an unsuccessful response.")
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if content_type not in {"application/json", "text/json"}:
                    raise EggCatalogueError("Official catalogue returned an unexpected content type.")
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_FEED_BYTES:
                        raise EggCatalogueError("Official catalogue exceeded the response size limit.")
                    chunks.append(chunk)
                body = b"".join(chunks)
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EggCatalogueError("Official catalogue returned invalid JSON.") from exc
        entries = validate_catalogue(payload)
        feed_hash = hashlib.sha256(body).hexdigest()
        now = _now()
        encoded = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with _database(database_path or get_database_path()) as connection:
            connection.execute(
                """
                INSERT INTO egg_catalogue_cache
                    (cache_key, entries_json, feed_sha256, fetched_at, last_checked_at, last_error_code)
                VALUES ('official', ?, ?, ?, ?, NULL)
                ON CONFLICT(cache_key) DO UPDATE SET
                    entries_json=excluded.entries_json,
                    feed_sha256=excluded.feed_sha256,
                    fetched_at=excluded.fetched_at,
                    last_checked_at=excluded.last_checked_at,
                    last_error_code=NULL
                """,
                (encoded, feed_hash, now, now),
            )
        return {
            "status": "current",
            "entry_count": len(entries),
            "feed_sha256": feed_hash,
            "fetched_at": now,
            "last_checked_at": now,
            "last_error_code": None,
            "duration_ms": max(0, int((time.perf_counter() - started) * 1000)),
        }
    except (httpx.HTTPError, OSError, EggCatalogueError) as exc:
        error_code = (
            "invalid_catalogue"
            if isinstance(exc, EggCatalogueError)
            else "upstream_unavailable"
        )
        now = _now()
        with _database(database_path or get_database_path()) as connection:
            connection.execute(
                """
                UPDATE egg_catalogue_cache
                SET last_checked_at=?, last_error_code=?
                WHERE cache_key='official'
                """,
                (now, error_code),
            )
        logger.warning("Egg catalogue refresh failed safely (%s).", error_code)
        status = get_catalogue_status(database_path=database_path)
        status["status"] = "stale" if status["entry_count"] else "unavailable"
        status["last_checked_at"] = now
        status["last_error_code"] = error_code
        status["duration_ms"] = max(0, int((time.perf_counter() - started) * 1000))
        return status


async def run_catalogue_scheduler(*, database_path=None, interval_seconds: int = 604800) -> None:
    """Run one weekly check at most, sleeping lightly between due-time checks."""
    if isinstance(interval_seconds, bool) or not 86400 <= interval_seconds <= 2592000:
        raise ValueError("Egg catalogue interval must be between one and thirty days.")
    await asyncio.sleep(30)
    while True:
        status = get_catalogue_status(database_path=database_path)
        checked = status.get("last_checked_at")
        due = True
        if isinstance(checked, str):
            try:
                due = datetime.now(UTC) - datetime.fromisoformat(checked) >= timedelta(seconds=interval_seconds)
            except ValueError:
                due = True
        if due:
            await refresh_catalogue(database_path=database_path)
        await asyncio.sleep(3600)
