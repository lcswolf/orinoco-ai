"""Read-only, bounded operational checks for the admin diagnostics screen."""
from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import sqlite3
import stat
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from orinoco import __version__
from orinoco.db import get_database_path
from orinoco.resources import detect_resources, resolve_ai_threads

OLLAMA_API_BASE = "http://127.0.0.1:11434"
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
_COMMIT_SHA = re.compile(r"[a-f0-9]{7,40}")
_TIMEZONE = re.compile(r"[A-Za-z0-9_+/-]{1,64}")


def _result(name: str, status: str, summary: str, **details: Any) -> dict[str, Any]:
    return {"name": name, "status": status, "summary": summary, **details}


def _safe_runtime_metadata() -> dict[str, str | None]:
    """Return a small runtime fingerprint without hostnames or arbitrary environment data."""
    commit = os.environ.get("ORINOCO_COMMIT", "").strip().lower()
    return {
        "python_version": platform.python_version(),
        "platform": platform.system(),
        "architecture": platform.machine(),
        "commit": commit if _COMMIT_SHA.fullmatch(commit) else None,
    }


def _safe_configuration_summary() -> dict[str, str | int | bool | None]:
    """Expose only validated, non-secret operational settings from an explicit allowlist."""
    model = os.environ.get("AI_MODEL", "").strip()
    context = os.environ.get("MODEL_CONTEXT", "").strip()
    timezone_name = os.environ.get("TIMEZONE", "").strip()
    safe_model = model if _MODEL_NAME.fullmatch(model) else None
    safe_context: int | None = None
    if context.isdigit() and len(context) <= 6 and 1 <= int(context) <= 131072:
        safe_context = int(context)
    safe_timezone = timezone_name if _TIMEZONE.fullmatch(timezone_name) else None

    summary: dict[str, str | int | bool | None] = {
        "selected_model": safe_model,
        "model_context": safe_context,
        "timezone": safe_timezone,
    }
    for key, output_name in (
        ("AUTO_DOWNLOAD_MODEL", "auto_download_model"),
        ("AUTO_SAVE_MEMORIES", "auto_save_memories"),
        ("ENABLE_WEB_SEARCH", "web_search_enabled"),
        ("ORINOCO_BACKUP_ENABLED", "automatic_backups_enabled"),
    ):
        value = os.environ.get(key, "").strip().lower()
        summary[output_name] = value == "true" if value in {"true", "false"} else None
    return summary


def check_database() -> dict[str, Any]:
    """Run SQLite quick_check using a read-only connection; never migrate or write."""
    path = get_database_path()
    if not path.exists():
        return _result("database", "fail", "The database file does not exist.")
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            row = connection.execute("PRAGMA quick_check(1)").fetchone()
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        finally:
            connection.close()
        if not row or row[0] != "ok":
            return _result("database", "fail", "SQLite reported an integrity problem.")
        return _result("database", "pass", "Database is readable and passed its integrity check.", schema_version=version)
    except (OSError, sqlite3.Error, ValueError):
        return _result("database", "fail", "Database could not be checked.")


def check_storage() -> list[dict[str, Any]]:
    """Check expected persistent directories and available disk space without writing."""
    root = get_database_path().parent
    checks: list[dict[str, Any]] = []
    for name in ("data", "logs", "documents", "backups", "models"):
        path = root if name == "data" else root / name
        try:
            exists = path.is_dir()
            writable = exists and os.access(path, os.W_OK)
            status = "pass" if exists and writable else "warning"
            summary = "Directory exists and is writable." if exists and writable else (
                "Directory exists but is not writable." if exists else "Directory has not been created yet."
            )
            checks.append(_result(f"storage_{name}", status, summary))
        except OSError:
            checks.append(_result(f"storage_{name}", "warning", "Directory status could not be checked."))
    try:
        usage = shutil.disk_usage(root if root.exists() else root.parent)
        checks.append(_result(
            "disk_space",
            "pass" if usage.free >= 512 * 1024 * 1024 else "warning",
            "Available disk space checked.",
            free_bytes=usage.free,
        ))
    except OSError:
        checks.append(_result("disk_space", "warning", "Available disk space could not be checked."))
    return checks


async def check_ollama(model: str | None = None) -> dict[str, Any]:
    """Check only the local Ollama API; never trigger model downloads or inference."""
    selected = model or os.environ.get("AI_MODEL", "qwen3:4b")
    try:
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            response = await client.get(f"{OLLAMA_API_BASE}/api/tags")
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
            return _result("ollama", "fail", "The local model service returned an invalid response.")
        available = {
            item.get("name") or item.get("model")
            for item in payload["models"]
            if isinstance(item, dict)
        }
        if selected not in available:
            return _result("ollama", "warning", "The model service is running, but the selected model is not installed.", selected_model=selected)
        return _result("ollama", "pass", "The model service is running and the selected model is installed.", selected_model=selected)
    except (httpx.HTTPError, ValueError):
        return _result("ollama", "fail", "The local model service could not be reached.")


async def run_diagnostics() -> dict[str, Any]:
    """Collect safe, read-only checks and a minimal version summary."""
    checks = [check_database(), *check_storage(), await check_ollama()]
    overall = "fail" if any(item["status"] == "fail" for item in checks) else (
        "warning" if any(item["status"] == "warning" for item in checks) else "pass"
    )
    # Refresh memory usage for each diagnostics request; CPU selection remains
    # cached at application startup in the web process.
    profile = detect_resources()
    from orinoco.performance import recent_performance

    return {
        "status": overall,
        "performance": recent_performance(),
        "version": __version__,
        "runtime": _safe_runtime_metadata(),
        "configuration": _safe_configuration_summary(),
        "resources": {
            **profile.as_dict(),
            "ai_threads": resolve_ai_threads(profile),
        },
        "checks": checks,
    }


def _safe_recent_log_events(path: Path, limit_bytes: int = 256 * 1024) -> tuple[str, bool]:
    """Export bounded operational metadata using directory-relative, no-follow opens."""
    if limit_bytes < 1 or limit_bytes > 1024 * 1024:
        raise ValueError("Log export limit is outside the permitted range.")
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    directory_flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    file_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        # Open the directory first, then resolve the filename relative to that
        # descriptor. This avoids the path-check/open race on the log file.
        directory_fd = os.open(path.parent, directory_flags)
    except OSError:
        return "", False
    try:
        directory_stat = os.fstat(directory_fd)
        if not stat.S_ISDIR(directory_stat.st_mode):
            return "", False
        try:
            descriptor = os.open(path.name, file_flags, dir_fd=directory_fd)
        except OSError:
            return "", False
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode):
                return "", False
            truncated = metadata.st_size > limit_bytes
            if truncated:
                os.lseek(descriptor, metadata.st_size - limit_bytes, os.SEEK_SET)
            chunks: list[bytes] = []
            remaining = limit_bytes
            while remaining > 0:
                chunk = os.read(descriptor, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks).decode("utf-8", errors="replace")
        finally:
            os.close(descriptor)
    finally:
        os.close(directory_fd)

    safe_records: list[str] = []
    for line in raw.splitlines()[-500:]:
        try:
            record = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue

        # Every exported value is type-checked, length-bounded and restricted
        # to a conservative character set. No arbitrary log data is copied.
        event_code = record.get("event_code")
        if not isinstance(event_code, str) or not re.fullmatch(r"[a-z0-9_.-]{1,80}", event_code):
            continue
        safe: dict[str, str | int | float] = {"event_code": event_code}

        level = record.get("level")
        if isinstance(level, str) and level in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            safe["level"] = level

        logger = record.get("logger")
        if isinstance(logger, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", logger):
            safe["logger"] = logger

        request_id = record.get("request_id")
        if isinstance(request_id, str) and re.fullmatch(r"[a-f0-9]{32}", request_id):
            safe["request_id"] = request_id

        timestamp = record.get("timestamp")
        if isinstance(timestamp, str) and re.fullmatch(r"[0-9T:+.Z-]{1,40}", timestamp):
            safe["timestamp"] = timestamp

        safe_records.append(json.dumps(safe, ensure_ascii=True, separators=(",", ":")))
    return "\n".join(safe_records) + ("\n" if safe_records else ""), truncated


def build_error_log() -> str:
    """Build a bounded, redacted text export of recent warning/error events."""
    from orinoco.logging_config import redact_text

    log_dir = get_database_path().parent / "logs"
    filenames = ("orinoco.log.3", "orinoco.log.2", "orinoco.log.1", "orinoco.log")
    total_limit = 512 * 1024
    per_file_limit = 128 * 1024
    output: list[str] = [
        "Orinoco error log",
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        "Includes WARNING, ERROR and CRITICAL events with a validated event code.",
        "Credentials are redacted. Chat content, prompts, replies, memories and documents are not exported.",
        "",
    ]
    remaining = total_limit
    exported = 0
    truncated = False

    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    directory_flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    file_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        directory_fd = os.open(log_dir, directory_flags)
    except OSError:
        directory_fd = None

    if directory_fd is not None:
        try:
            if not stat.S_ISDIR(os.fstat(directory_fd).st_mode):
                return "\\n".join(output + ["No safe log directory is available."])
            for filename in filenames:
                if remaining <= 0:
                    truncated = True
                    break
                try:
                    descriptor = os.open(filename, file_flags, dir_fd=directory_fd)
                except OSError:
                    continue
                try:
                    metadata = os.fstat(descriptor)
                    if not stat.S_ISREG(metadata.st_mode):
                        continue
                    read_limit = min(per_file_limit, remaining)
                    if metadata.st_size > read_limit:
                        os.lseek(descriptor, metadata.st_size - read_limit, os.SEEK_SET)
                        truncated = True
                    chunks: list[bytes] = []
                    bytes_left = read_limit
                    while bytes_left:
                        chunk = os.read(descriptor, min(65536, bytes_left))
                        if not chunk:
                            break
                        chunks.append(chunk)
                        bytes_left -= len(chunk)
                    raw = b"".join(chunks).decode("utf-8", errors="replace")
                finally:
                    os.close(descriptor)

                section: list[str] = []
                for line in raw.splitlines()[-1000:]:
                    if len(line) > 16384:
                        truncated = True
                        continue
                    try:
                        record = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(record, dict):
                        continue
                    level = record.get("level")
                    if not isinstance(level, str) or level not in {"WARNING", "ERROR", "CRITICAL"}:
                        continue
                    event_code = record.get("event_code")
                    logger = record.get("logger")
                    timestamp = record.get("timestamp")
                    if not isinstance(event_code, str) or not re.fullmatch(r"[a-z0-9_.-]{1,80}", event_code):
                        continue
                    if not isinstance(logger, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", logger):
                        continue
                    if not isinstance(timestamp, str) or not re.fullmatch(r"[0-9T:+.Z-]{1,40}", timestamp):
                        timestamp = "unknown time"
                    request_id = record.get("request_id")
                    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
                        request_id = "-"
                    message = record.get("message")
                    if not isinstance(message, str):
                        message = ""
                    message = redact_text(message[:2000])
                    exception = record.get("exception")
                    if not isinstance(exception, str):
                        exception = ""
                    exception = redact_text(exception[-8000:])
                    entry = [
                        f"[{timestamp}] {level} {logger} ({event_code})",
                        f"Request ID: {request_id}",
                    ]
                    if message:
                        entry.append("Message: " + message)
                    if exception:
                        entry.extend(["Traceback:", exception])
                    entry.append("")
                    section.extend(entry)

                if section:
                    block = f"--- {filename} ---\\n" + "\\n".join(section) + "\\n"
                    encoded_size = len(block.encode("utf-8"))
                    if encoded_size > remaining:
                        block = block.encode("utf-8")[:remaining].decode("utf-8", errors="ignore")
                        truncated = True
                        encoded_size = len(block.encode("utf-8"))
                    output.append(block)
                    remaining -= encoded_size
                    exported += 1
        finally:
            os.close(directory_fd)

    if not exported:
        output.append("No recent warning or error events with safe event codes were found.")
    if truncated:
        output.append("[Log export truncated to protect VPS memory and download size.]")
    result = "\\n".join(output).rstrip() + "\\n"
    encoded = result.encode("utf-8")
    if len(encoded) > total_limit:
        encoded = encoded[:total_limit]
        result = encoded.decode("utf-8", errors="ignore")
    return result


async def build_support_bundle() -> bytes:
    """Build a bounded in-memory ZIP containing diagnostics and safe event metadata."""
    report = await run_diagnostics()
    log_path = get_database_path().parent / "logs" / "orinoco.log"
    events, truncated = _safe_recent_log_events(log_path)
    created = datetime.now(timezone.utc).isoformat()
    manifest = {
        "created_at": created,
        "format_version": 1,
        "files": ["diagnostics.json", "logs/recent-events.jsonl", "manifest.json"],
        "log_window_truncated": truncated,
        "privacy": (
            "No conversations, prompts, replies, memories, documents, database files, "
            "environment values, credentials, free-form log messages or exception text are included."
        ),
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("diagnostics.json", json.dumps(report, ensure_ascii=True, indent=2))
        archive.writestr("logs/recent-events.jsonl", events)
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=True, indent=2))
    bundle = output.getvalue()
    if len(bundle) > 512 * 1024:
        raise RuntimeError("The generated support bundle exceeded its size limit.")
    return bundle
