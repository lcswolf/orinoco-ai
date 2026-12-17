"""Safe, read-only monitor for the official Pterodactyl Egg catalogue."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote, urlsplit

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


def _decode_json_document(body: bytes, *, label: str) -> object:
    """Decode bounded untrusted JSON and reject excessive nesting before parsing."""
    try:
        raw = body.decode("utf-8")
    except UnicodeDecodeError:
        raise EggCatalogueError(f"{label} returned invalid JSON.") from None

    depth = 0
    in_string = False
    escaped = False
    for character in raw:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > 100:
                raise EggCatalogueError(f"{label} returned invalid JSON (nesting limit exceeded).")
        elif character in "]}":
            depth = max(0, depth - 1)

    try:
        return json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        raise EggCatalogueError(f"{label} returned invalid JSON.") from None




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
        payload = _decode_json_document(body, label="Official catalogue")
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


MAX_EGG_BYTES = 2 * 1024 * 1024
MAX_EGG_VERSIONS = 20
SENSITIVE_EGG_FIELDS = {"scripts", "startup", "docker_images", "config", "file_denylist", "variables", "features"}


def validate_egg_definition(payload: object) -> dict[str, object]:
    """Validate the supported Pterodactyl Egg export structure without executing content."""
    if not isinstance(payload, dict) or len(payload) > 80:
        raise EggCatalogueError("Egg definition has an unexpected structure.")

    for key, maximum in (("name", 191), ("author", 191), ("startup", 5000)):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise EggCatalogueError(f"Egg definition field {key} is missing or invalid.")
    author = str(payload["author"]).strip()
    if not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", author):
        raise EggCatalogueError("Egg definition author must be a valid email address.")
    description = payload.get("description", "")
    if not isinstance(description, str) or len(description) > 10000:
        raise EggCatalogueError("Egg definition description is invalid.")

    config = payload.get("config")
    scripts = payload.get("scripts")
    if not isinstance(config, dict) or not isinstance(scripts, dict):
        raise EggCatalogueError("Egg definition configuration or scripts are invalid.")
    for config_key in ("files", "startup", "logs"):
        config_value = config.get(config_key, "{}")
        if isinstance(config_value, str):
            try:
                config_value = json.loads(config_value)
            except (json.JSONDecodeError, RecursionError) as exc:
                raise EggCatalogueError("Egg definition configuration JSON is invalid.") from exc
        if not isinstance(config_value, dict):
            raise EggCatalogueError("Egg definition configuration maps are invalid.")
    stop_command = config.get("stop")
    if stop_command is not None and (not isinstance(stop_command, str) or len(stop_command) > 191):
        raise EggCatalogueError("Egg stop command is invalid.")

    installation = scripts.get("installation")
    if not isinstance(installation, dict):
        raise EggCatalogueError("Egg installation script is missing or invalid.")
    install_script = installation.get("script")
    install_container = installation.get("container")
    entrypoint = installation.get("entrypoint")
    if not isinstance(install_script, str) or len(install_script) > 500_000:
        raise EggCatalogueError("Egg installation script is missing or exceeds the size limit.")
    if not isinstance(install_container, str) or not install_container.strip() or len(install_container) > 191:
        raise EggCatalogueError("Egg installation container image is missing or invalid.")
    if entrypoint is not None and (not isinstance(entrypoint, str) or len(entrypoint) > 191):
        raise EggCatalogueError("Egg installation entrypoint is invalid.")

    docker_images = payload.get("docker_images", payload.get("images"))
    if docker_images is not None:
        if not isinstance(docker_images, dict) or not 1 <= len(docker_images) <= 50:
            raise EggCatalogueError("Egg Docker image map is invalid.")
        for label, image in docker_images.items():
            if (not isinstance(label, str) or not label.strip() or len(label) > 120
                    or not isinstance(image, str) or not image.strip() or len(image) > 191):
                raise EggCatalogueError("Egg Docker image entry is invalid.")
    elif payload.get("image") is not None:
        if not isinstance(payload["image"], str) or not payload["image"].strip() or len(payload["image"]) > 191:
            raise EggCatalogueError("Egg Docker image is invalid.")

    variables = payload.get("variables", [])
    if not isinstance(variables, list) or len(variables) > 200:
        raise EggCatalogueError("Egg variables must be a bounded list.")
    seen_variables: set[str] = set()
    reserved_variables = {"SERVER_MEMORY", "SERVER_IP", "SERVER_PORT", "ENV", "HOME", "USER", "STARTUP", "SERVER_UUID", "UUID"}
    for variable in variables:
        if not isinstance(variable, dict):
            raise EggCatalogueError("Egg variable entry is invalid.")
        env_name = variable.get("env_variable")
        if (not isinstance(env_name, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", env_name)
                or env_name in reserved_variables or env_name in seen_variables):
            raise EggCatalogueError("Egg variable environment names must be unique, uppercase and non-reserved.")
        seen_variables.add(env_name)
        if not isinstance(variable.get("name"), str) or not variable["name"].strip() or len(variable["name"]) > 191:
            raise EggCatalogueError("Egg variable display name is invalid.")
        if not isinstance(variable.get("description", ""), str) or len(variable.get("description", "")) > 2000:
            raise EggCatalogueError("Egg variable description is invalid.")
        if not isinstance(variable.get("default_value", ""), (str, int, float)):
            raise EggCatalogueError("Egg variable default value is invalid.")
        if not isinstance(variable.get("user_viewable", False), bool) or not isinstance(variable.get("user_editable", False), bool):
            raise EggCatalogueError("Egg variable visibility/editability flags must be boolean.")
        if not isinstance(variable.get("rules", ""), str) or len(variable.get("rules", "")) > 500:
            raise EggCatalogueError("Egg variable validation rules are invalid.")
        field_type = variable.get("field_type", "text")
        if not isinstance(field_type, str) or field_type not in {"text", "password", "checkbox", "dropdown"}:
            raise EggCatalogueError("Egg variable field type is unsupported.")

    for list_key in ("features", "file_denylist"):
        values = payload.get(list_key, [])
        if not isinstance(values, list) or len(values) > 200 or any(not isinstance(item, str) or len(item) > 500 for item in values):
            raise EggCatalogueError(f"Egg {list_key} must be a bounded list of strings.")

    for key, value in payload.items():
        if not isinstance(key, str) or len(key) > 100:
            raise EggCatalogueError("Egg definition contains an invalid field name.")
        if isinstance(value, (dict, list, str)) and len(value) > 500_000:
            raise EggCatalogueError("Egg definition contains an oversized field.")
    return payload


def _ensure_definition_store(database_path=None) -> None:
    with _database(database_path or get_database_path()) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS egg_definition_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                catalogue_id TEXT NOT NULL,
                egg_name TEXT NOT NULL,
                source_url TEXT NOT NULL,
                upstream_hash TEXT,
                sha256 TEXT NOT NULL,
                definition_json TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                UNIQUE(catalogue_id, sha256)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_egg_definition_versions "
            "ON egg_definition_versions(catalogue_id, fetched_at DESC)"
        )


def get_egg_definition_review(catalogue_id: str, *, database_path=None) -> dict[str, object]:
    _ensure_definition_store(database_path)
    with _database(database_path or get_database_path()) as connection:
        rows = connection.execute(
            "SELECT id, catalogue_id, egg_name, source_url, upstream_hash, sha256, "
            "fetched_at, definition_json FROM egg_definition_versions "
            "WHERE catalogue_id=? ORDER BY fetched_at DESC, id DESC LIMIT ?",
            (catalogue_id, MAX_EGG_VERSIONS),
        ).fetchall()
    if not rows:
        return {"catalogue_id": catalogue_id, "status": "not_downloaded", "versions": []}
    versions = []
    for index, row in enumerate(rows):
        definition = json.loads(str(row["definition_json"]))
        changes: list[dict[str, object]] = []
        if index + 1 < len(rows):
            previous = json.loads(str(rows[index + 1]["definition_json"]))
            for field in sorted(set(previous) | set(definition)):
                if previous.get(field) != definition.get(field):
                    changes.append({
                        "field": field,
                        "sensitive": field in SENSITIVE_EGG_FIELDS,
                        "previous_present": field in previous,
                        "current_present": field in definition,
                    })
        versions.append({
            "id": int(row["id"]),
            "name": str(row["egg_name"]),
            "source_url": str(row["source_url"]),
            "upstream_hash": row["upstream_hash"],
            "sha256": str(row["sha256"]),
            "fetched_at": str(row["fetched_at"]),
            "change_count": len(changes),
            "changes": changes,
        })
    return {"catalogue_id": catalogue_id, "status": "cached", "versions": versions}


def _validate_catalogue_download_binding(entry: dict[str, object]) -> str:
    """Bind a raw GitHub URL to the exact repository, branch segment and catalogue file path."""
    url = _validate_download_url(entry.get("downloadUrl"))
    repo_parts = [part for part in urlsplit(str(entry.get("repo"))).path.split("/") if part]
    download_parts = [part for part in unquote(urlsplit(url).path).split("/") if part]
    expected_file_parts = str(entry.get("filePath", "")).split("/")
    middle = download_parts[len(repo_parts):-len(expected_file_parts)] if expected_file_parts else []
    if (
        len(repo_parts) != 2
        or len(expected_file_parts) < 1
        or download_parts[:len(repo_parts)] != repo_parts
        or len(middle) != 1
        or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", middle[0])
        or download_parts[len(repo_parts) + 1:] != expected_file_parts
    ):
        raise EggCatalogueError("Egg download URL does not match its catalogue repository and file path.")
    return url


async def download_egg_definition(catalogue_id: str, *, database_path=None) -> dict[str, object]:
    """Download one catalogue-listed Egg, validate it, and retain a bounded history."""
    catalogue = get_catalogue_status(database_path=database_path)
    entry = next((item for item in catalogue["entries"] if item["id"] == catalogue_id), None)
    if entry is None:
        raise EggCatalogueError("Egg is not present in the cached official catalogue.")
    url = _validate_catalogue_download_binding(entry)
    started = time.perf_counter()
    timeout = httpx.Timeout(15.0, connect=5.0)
    try:
        async with httpx.AsyncClient(
            timeout=timeout, trust_env=False, follow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "Orinoco-Egg-Catalogue-Monitor/1.0"},
        ) as client:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise EggCatalogueError("Egg definition source returned an unsuccessful response.")
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if content_type not in {"application/json", "text/json", "application/octet-stream"}:
                    raise EggCatalogueError("Egg definition source returned an unexpected content type.")
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_EGG_BYTES:
                        raise EggCatalogueError("Egg definition exceeded the response size limit.")
                    chunks.append(chunk)
                body = b"".join(chunks)
        payload = _decode_json_document(body, label="Egg definition")
        definition = validate_egg_definition(payload)
    except (httpx.HTTPError, OSError) as exc:
        raise EggCatalogueError("Egg definition could not be safely downloaded or parsed.") from exc
    digest = hashlib.sha256(body).hexdigest()
    now = _now()
    _ensure_definition_store(database_path)
    encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with _database(database_path or get_database_path()) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO egg_definition_versions "
            "(catalogue_id, egg_name, source_url, upstream_hash, sha256, definition_json, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (catalogue_id, str(entry["name"]), url, str(entry.get("hash") or ""), digest, encoded, now),
        )
        connection.execute(
            "DELETE FROM egg_definition_versions WHERE catalogue_id=? AND id NOT IN "
            "(SELECT id FROM egg_definition_versions WHERE catalogue_id=? "
            "ORDER BY fetched_at DESC, id DESC LIMIT ?)",
            (catalogue_id, catalogue_id, MAX_EGG_VERSIONS),
        )
    review = get_egg_definition_review(catalogue_id, database_path=database_path)
    review.update({
        "downloaded_sha256": digest,
        "fetched_at": now,
        "duration_ms": max(0, int((time.perf_counter() - started) * 1000)),
    })
    return review


def export_egg_definition(catalogue_id: str, version_id: int, *, database_path=None) -> tuple[dict[str, object], str]:
    """Return an exact previously validated snapshot for an administrator-approved export."""
    _ensure_definition_store(database_path)
    with _database(database_path or get_database_path()) as connection:
        row = connection.execute(
            "SELECT definition_json, sha256 FROM egg_definition_versions WHERE catalogue_id=? AND id=?",
            (catalogue_id, version_id),
        ).fetchone()
    if row is None:
        raise EggCatalogueError("Requested Egg definition version was not found.")
    definition = validate_egg_definition(json.loads(str(row["definition_json"])))
    return definition, str(row["sha256"])


def list_custom_egg_definitions(*, database_path=None) -> list[dict[str, object]]:
    """List administrator-authored definition drafts without returning script bodies."""
    _ensure_definition_store(database_path)
    with _database(database_path or get_database_path()) as connection:
        rows = connection.execute(
            """
            SELECT current.catalogue_id, current.egg_name, current.sha256,
                   current.fetched_at, current.definition_json
            FROM egg_definition_versions AS current
            JOIN (
                SELECT catalogue_id, MAX(id) AS latest_id
                FROM egg_definition_versions
                WHERE catalogue_id LIKE 'custom-%'
                GROUP BY catalogue_id
            ) AS latest ON latest.latest_id = current.id
            ORDER BY current.fetched_at DESC, current.id DESC
            LIMIT 100
            """
        ).fetchall()
    definitions = []
    for row in rows:
        definition = json.loads(str(row["definition_json"]))
        definitions.append({
            "id": str(row["catalogue_id"]),
            "name": str(row["egg_name"]),
            "author": str(definition.get("author", "")),
            "sha256": str(row["sha256"]),
            "created_at": str(row["fetched_at"]),
        })
    return definitions


def create_custom_egg_definition(payload: object, *, database_path=None) -> dict[str, object]:
    """Validate and retain an administrator-authored draft; never execute or import it."""
    definition = validate_egg_definition(payload)
    encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_EGG_BYTES:
        raise EggCatalogueError("Custom definition exceeded the response size limit.")
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    catalogue_id = "custom-" + uuid.uuid4().hex
    created_at = _now()
    _ensure_definition_store(database_path)
    with _database(database_path or get_database_path()) as connection:
        connection.execute(
            "INSERT INTO egg_definition_versions "
            "(catalogue_id, egg_name, source_url, upstream_hash, sha256, definition_json, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (catalogue_id, str(definition["name"]).strip(), "local:administrator-created",
             "local", digest, encoded, created_at),
        )
    return {
        "id": catalogue_id,
        "name": str(definition["name"]).strip(),
        "sha256": digest,
        "created_at": created_at,
        "status": "draft",
        "review": get_egg_definition_review(catalogue_id, database_path=database_path),
    }


def compare_catalogue_with_installed_eggs(
    catalogue_entries: list[dict[str, object]],
    installed_eggs: list[dict[str, object]],
) -> dict[str, object]:
    """Produce conservative name-only hints; never claim identity from names alone."""
    def key(value: object) -> str:
        if not isinstance(value, str):
            return ""
        return re.sub(r"[^a-z0-9]+", "", value.casefold())

    indexed: dict[str, list[dict[str, object]]] = {}
    for egg in installed_eggs:
        name_key = key(egg.get("name"))
        if name_key:
            indexed.setdefault(name_key, []).append(egg)

    matched_panel_ids: set[int] = set()
    comparisons = []
    for entry in catalogue_entries:
        name_key = key(entry.get("name"))
        matches = indexed.get(name_key, []) if name_key else []
        safe_matches = []
        for egg in matches:
            egg_id = egg.get("id")
            if isinstance(egg_id, int) and not isinstance(egg_id, bool):
                matched_panel_ids.add(egg_id)
            safe_matches.append({
                "panel_egg_id": egg.get("id"),
                "panel_egg_name": egg.get("name"),
                "nest_id": egg.get("nest_id"),
                "nest_name": egg.get("nest_name"),
                "updated_at": egg.get("updated_at"),
            })
        comparisons.append({
            "catalogue_id": entry.get("id"),
            "catalogue_name": entry.get("name"),
            "category": entry.get("category"),
            "status": "possible_name_match" if matches else "not_found_by_name",
            "match_confidence": "low",
            "warning": (
                "Name similarity is not proof of identity. Check the Egg source, author, variables and local customisations before updating."
                if matches else
                "No installed Egg with the same normalised name was found. This does not prove the Egg is absent; it may have been renamed or customised."
            ),
            "matches": safe_matches,
        })
    unmatched = [
        {
            "panel_egg_id": egg.get("id"),
            "panel_egg_name": egg.get("name"),
            "nest_id": egg.get("nest_id"),
            "nest_name": egg.get("nest_name"),
            "updated_at": egg.get("updated_at"),
        }
        for egg in installed_eggs
        if isinstance(egg.get("id"), int)
        and not isinstance(egg.get("id"), bool)
        and egg.get("id") not in matched_panel_ids
    ]
    return {
        "comparison_method": "normalised_exact_name_only",
        "identity_verified": False,
        "catalogue_count": len(catalogue_entries),
        "installed_egg_count": len(installed_eggs),
        "possible_match_count": sum(item["status"] == "possible_name_match" for item in comparisons),
        "not_found_count": sum(item["status"] == "not_found_by_name" for item in comparisons),
        "comparisons": comparisons,
        "unmatched_installed_eggs": unmatched,
    }
