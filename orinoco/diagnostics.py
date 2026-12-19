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
from orinoco.adaptive_cpu import get_shared_adaptive_cpu_controller
from orinoco.db import get_database_path
from orinoco.resources import detect_resources

OLLAMA_API_BASE = "http://127.0.0.1:11434"
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
_COMMIT_SHA = re.compile(r"[a-f0-9]{7,40}")
_BUILD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
_APP_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,79}")
_TIMEZONE = re.compile(r"[A-Za-z0-9_+/-]{1,64}")


def _result(name: str, status: str, summary: str, **details: Any) -> dict[str, Any]:
    return {"name": name, "status": status, "summary": summary, **details}


def _cpu_load_percent(cpu_count: int) -> float | None:
    """Return one-minute system load relative to allocated CPUs, not CPU utilisation."""
    if isinstance(cpu_count, bool) or cpu_count < 1:
        return None
    try:
        load_average = float(os.getloadavg()[0])
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    if not 0 <= load_average < float("inf"):
        return None
    return round(min(100.0, (load_average / cpu_count) * 100), 1)


def _safe_runtime_metadata() -> dict[str, str | None]:
    """Return a small runtime fingerprint without hostnames or arbitrary environment data."""
    build = os.environ.get("ORINOCO_BUILD", "dev").strip()
    legacy_commit = os.environ.get("ORINOCO_COMMIT", "").strip().lower()
    commit_candidate = build.lower() if _COMMIT_SHA.fullmatch(build.lower()) else legacy_commit
    return {
        "python_version": platform.python_version(),
        "platform": platform.system(),
        "architecture": platform.machine(),
        "build": build if _BUILD_ID.fullmatch(build) else None,
        "commit": commit_candidate if _COMMIT_SHA.fullmatch(commit_candidate) else None,
    }


def _runtime_version() -> str:
    """Return the published application version, with a safe package fallback."""
    configured = os.environ.get("ORINOCO_VERSION", "").strip()
    return configured if _APP_VERSION.fullmatch(configured) else __version__


def _safe_configuration_summary() -> dict[str, str | int | bool | None]:
    """Expose only validated, non-secret operational settings from an explicit allowlist."""
    from orinoco.runtime_settings import get_runtime_setting

    model = str(get_runtime_setting("ai.model")).strip()
    context = str(get_runtime_setting("ai.context")).strip()
    timezone_name = str(get_runtime_setting("system.timezone")).strip()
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
    summary["auto_save_memories"] = bool(get_runtime_setting("privacy.auto_save_memories"))
    summary["web_search_enabled"] = bool(get_runtime_setting("modules.web_research"))
    summary["discord_enabled"] = bool(get_runtime_setting("modules.discord"))
    summary["hosting_support_enabled"] = bool(get_runtime_setting("modules.hosting_support"))
    summary["game_server_status_enabled"] = bool(get_runtime_setting("modules.game_server_status"))
    summary["cpu_mode"] = str(get_runtime_setting("ai.cpu_mode"))
    summary["automatic_backups_enabled"] = bool(get_runtime_setting("backups.enabled"))
    for key, output_name in (
        ("AUTO_DOWNLOAD_MODEL", "auto_download_model"),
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
    if model is None:
        from orinoco.runtime_settings import get_runtime_setting
        selected = str(get_runtime_setting("ai.model"))
    else:
        selected = model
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


def check_backup_scheduler() -> dict[str, Any]:
    """Read bounded, non-secret backup scheduler state without following links."""
    from orinoco.runtime_settings import get_runtime_setting

    try:
        enabled = get_runtime_setting("backups.enabled")
    except Exception:
        return _result(
            "backup_scheduler", "warning",
            "Automatic backup configuration could not be read.",
            enabled=None, state="unknown",
        )
    if not isinstance(enabled, bool):
        return _result(
            "backup_scheduler", "warning",
            "Automatic backup configuration is invalid.",
            enabled=None, state="unknown",
        )
    if not enabled:
        return _result(
            "backup_scheduler", "skipped",
            "Automatic backups are disabled; use the configured Pterodactyl backup process if applicable.",
            enabled=False, state="disabled",
        )

    raw_root = os.environ.get("ORINOCO_BACKUP_PATH", "").strip()
    root = Path(raw_root).expanduser() if raw_root else get_database_path().parent / "backups"
    try:
        directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        directory_fd = os.open(root, directory_flags)
    except OSError:
        return _result(
            "backup_scheduler", "warning",
            "Backup scheduler status is not available yet.",
            enabled=True, state="unknown",
        )
    try:
        try:
            descriptor = os.open(
                ".scheduler-status.json",
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
                dir_fd=directory_fd,
            )
        except OSError:
            return _result(
                "backup_scheduler", "warning",
                "Backup scheduler has not recorded a completed status yet.",
                enabled=True, state="unknown",
            )
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 8192:
                raise ValueError("unsafe status file")
            raw = os.read(descriptor, 8193)
            if len(raw) > 8192:
                raise ValueError("oversized status file")
        finally:
            os.close(descriptor)
    except (OSError, ValueError):
        return _result(
            "backup_scheduler", "warning",
            "Backup scheduler status could not be read safely.",
            enabled=True, state="unknown",
        )
    finally:
        os.close(directory_fd)

    try:
        state = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        state = None
    if not isinstance(state, dict):
        return _result(
            "backup_scheduler", "warning",
            "Backup scheduler status is malformed.",
            enabled=True, state="unknown",
        )

    def safe_timestamp(key: str) -> str | None:
        value = state.get(key)
        if not isinstance(value, str) or len(value) > 64:
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc).isoformat()

    last_attempt = safe_timestamp("last_attempt_at")
    last_success = safe_timestamp("last_success_at")
    last_error = state.get("last_error")
    failed = isinstance(last_error, str) and bool(last_error.strip())
    status = "failed" if failed else ("success" if last_success else "pending")
    check_status = "warning" if failed or not last_success else "pass"
    details: dict[str, Any] = {
        "enabled": True,
        "state": status,
        "last_attempt_at": last_attempt,
        "last_success_at": last_success,
    }
    # Export only the exception class, never the error message or remote response.
    if failed:
        error_type = last_error.split(":", 1)[0].strip()
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,79}", error_type):
            details["last_error_type"] = error_type
    upload = state.get("last_upload")
    if isinstance(upload, dict) and isinstance(upload.get("verified"), bool):
        details["remote_upload_verified"] = upload["verified"]
    pruned = state.get("last_pruned_count")
    if isinstance(pruned, int) and not isinstance(pruned, bool) and 0 <= pruned <= 100000:
        details["last_pruned_count"] = pruned

    summary = (
        "The most recent backup attempt failed; inspect the local scheduler log for details."
        if failed else
        "The most recent backup completed successfully."
        if last_success else
        "Automatic backups are enabled but no successful backup is recorded yet."
    )
    return _result("backup_scheduler", check_status, summary, **details)


async def run_diagnostics() -> dict[str, Any]:
    """Collect safe, read-only checks and a minimal version summary."""
    checks = [check_database(), *check_storage(), await check_ollama(), check_backup_scheduler()]
    overall = "fail" if any(item["status"] == "fail" for item in checks) else (
        "warning" if any(item["status"] == "warning" for item in checks) else "pass"
    )
    # Refresh memory usage for each diagnostics request; CPU selection remains
    # cached at application startup in the web process.
    profile = detect_resources()
    from orinoco.performance import recent_performance
    from orinoco.runtime_settings import get_runtime_setting

    controller = get_shared_adaptive_cpu_controller(
        profile.cpu_count,
        str(get_runtime_setting("ai.threads")),
        str(get_runtime_setting("ai.cpu_mode")),
    )
    return {
        "status": overall,
        "performance": recent_performance(database_path=get_database_path()),
        "version": _runtime_version(),
        "runtime": _safe_runtime_metadata(),
        "configuration": _safe_configuration_summary(),
        "resources": {
            **profile.as_dict(),
            "cpu_load_percent": _cpu_load_percent(profile.cpu_count),
            # Report the live shared controller used by OllamaClient, including
            # adaptive changes, rather than a separate static default estimate.
            "ai_threads": controller.threads,
        },
        "checks": checks,
    }


def _safe_recent_log_events(
    path: Path, limit_bytes: int = 256 * 1024, line_limit: int = 500
) -> tuple[str, bool]:
    """Export bounded operational metadata using directory-relative, no-follow opens."""
    if limit_bytes < 1 or limit_bytes > 1024 * 1024:
        raise ValueError("Log export limit is outside the permitted range.")
    if line_limit not in {500, 2000}:
        raise ValueError("Log line limit is outside the permitted range.")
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
    for line in raw.splitlines()[-line_limit:]:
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

        cpu_percent = record.get("cpu_percent")
        if (
            isinstance(cpu_percent, (int, float))
            and not isinstance(cpu_percent, bool)
            and 0 <= cpu_percent <= 100
        ):
            safe["cpu_percent"] = cpu_percent

        for key, maximum in (("cpu_count", 256), ("inference_threads", 64), ("http_status", 599)):
            value = record.get(key)
            minimum = 100 if key == "http_status" else 1
            if isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum:
                safe[key] = value

        for key, pattern in (
            ("error_code", r"[a-z0-9_.-]{1,64}"),
            ("failure_stage", r"[a-z0-9_.-]{1,64}"),
            ("stage", r"[a-z0-9_.-]{1,64}"),
            ("correlation_id", r"[A-Za-z0-9_-]{8,64}"),
            ("response_shape", r"[a-z0-9_.-]{1,64}"),
            ("model", r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}"),
        ):
            value = record.get(key)
            if isinstance(value, str) and re.fullmatch(pattern, value):
                safe[key] = value

        # Pterodactyl permission diagnostics are deliberately limited to
        # safe booleans, a bounded count, and the three supported power permissions.
        for key in (
            "permission_meta_present", "owner_flag_present", "owner_flag_value",
            "user_permissions_present", "user_permissions_is_list",
        ):
            value = record.get(key)
            if isinstance(value, bool):
                safe[key] = value

        permission_count = record.get("user_permissions_count")
        if isinstance(permission_count, int) and not isinstance(permission_count, bool) and 0 <= permission_count <= 100:
            safe["user_permissions_count"] = permission_count

        allowed_permissions = {"control.start", "control.stop", "control.restart"}
        required_permission = record.get("required_permission")
        if isinstance(required_permission, str) and required_permission in allowed_permissions:
            safe["required_permission"] = required_permission
        granted_permissions = record.get("granted_permissions")
        if isinstance(granted_permissions, (list, tuple, set)):
            safe_permissions = sorted(
                item for item in granted_permissions
                if isinstance(item, str) and item in allowed_permissions
            )
            if safe_permissions:
                safe["granted_permissions"] = safe_permissions

        latency_ms = record.get("latency_ms")
        if isinstance(latency_ms, (int, float)) and not isinstance(latency_ms, bool) and 0 <= latency_ms <= 3_600_000:
            safe["latency_ms"] = latency_ms

        safe_records.append(json.dumps(safe, ensure_ascii=True, separators=(",", ":")))
    return "\n".join(safe_records) + ("\n" if safe_records else ""), truncated


def build_error_log() -> str:
    """Build a bounded text export containing operational metadata only.

    Free-form messages and exception text are deliberately excluded: even
    credential redaction cannot prove that those fields contain no user data.
    """
    log_dir = get_database_path().parent / "logs"
    filenames = ("orinoco.log.3", "orinoco.log.2", "orinoco.log.1", "orinoco.log", "discord-worker.log.3", "discord-worker.log.2", "discord-worker.log.1", "discord-worker.log")
    total_limit = 512 * 1024
    output: list[str] = [
        "Orinoco error event summary",
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        "Includes WARNING, ERROR and CRITICAL event metadata only.",
        "Free-form messages, prompts, replies, memories, documents and tracebacks are not exported.",
        "",
    ]
    remaining = total_limit
    exported = 0
    truncated = False

    for filename in filenames:
        if remaining <= 0:
            truncated = True
            break
        events, file_truncated = _safe_recent_log_events(
            log_dir / filename,
            limit_bytes=min(128 * 1024, remaining),
        )
        truncated = truncated or file_truncated
        if not events:
            continue

        section: list[str] = []
        for line in events.splitlines():
            try:
                record = json.loads(line)
            except (TypeError, ValueError):
                continue
            if not isinstance(record, dict):
                continue
            level = record.get("level")
            if level not in {"WARNING", "ERROR", "CRITICAL"}:
                continue
            timestamp = record.get("timestamp", "unknown time")
            logger = record.get("logger", "unknown")
            event_code = record.get("event_code", "unknown")
            request_id = record.get("request_id", "-")
            detail = ""
            if event_code == "llm.request_failed":
                error_code = record.get("error_code", "unknown")
                failure_stage = record.get("failure_stage", "unknown")
                model = record.get("model", "unknown")
                detail = f" Failure: {error_code} at {failure_stage}; model: {model}."
                http_status = record.get("http_status")
                if isinstance(http_status, int):
                    detail += f" HTTP status: {http_status}."
                latency_ms = record.get("latency_ms")
                if isinstance(latency_ms, (int, float)):
                    detail += f" Elapsed: {latency_ms} ms."
            elif event_code in {"discord.server_support_failed", "discord.server_support_upload_registration_failed"}:
                stage = record.get("stage")
                correlation_id = record.get("correlation_id")
                if isinstance(stage, str) and re.fullmatch(r"[a-z0-9_.-]{1,64}", stage):
                    detail += f" Stage: {stage}."
                if isinstance(correlation_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", correlation_id):
                    detail += f" Correlation ID: {correlation_id}."
            elif event_code == "hosting.power_permission_denied":
                required = record.get("required_permission")
                if isinstance(required, str) and required in {"control.start", "control.stop", "control.restart"}:
                    detail += f" required={required}"
                owner_flag = record.get("owner_flag_value")
                if isinstance(owner_flag, bool):
                    detail += f" owner={str(owner_flag).lower()}"
                for key, output_key in (
                    ("permission_meta_present", "meta_present"),
                    ("owner_flag_present", "owner_flag_present"),
                    ("user_permissions_present", "permissions_present"),
                    ("user_permissions_is_list", "permissions_is_list"),
                ):
                    value = record.get(key)
                    if isinstance(value, bool):
                        detail += f" {output_key}={str(value).lower()}"
                permission_count = record.get("user_permissions_count")
                if isinstance(permission_count, int) and not isinstance(permission_count, bool) and 0 <= permission_count <= 100:
                    detail += f" permissions_count={permission_count}"
                granted = record.get("granted_permissions")
                if isinstance(granted, (list, tuple, set)):
                    safe_granted = sorted(
                        item for item in granted
                        if isinstance(item, str) and item in {"control.start", "control.stop", "control.restart"}
                    )
                    if safe_granted:
                        detail += f" granted={','.join(safe_granted)}"
            elif event_code == "performance.high_cpu":
                cpu_percent = record.get("cpu_percent")
                cpu_count = record.get("cpu_count")
                inference_threads = record.get("inference_threads")
                if (
                    isinstance(cpu_percent, (int, float))
                    and isinstance(cpu_count, int)
                    and isinstance(inference_threads, int)
                ):
                    detail = (
                        f" CPU pressure: {cpu_percent}% of {cpu_count} allocated CPUs; "
                        f"inference threads: {inference_threads}."
                    )
            section.append(
                f"[{timestamp}] {level} {logger} ({event_code}) "
                f"Request ID: {request_id}.{detail}"
            )

        if section:
            block = f"--- {filename} ---\n" + "\n".join(section) + "\n"
            encoded = block.encode("utf-8")
            if len(encoded) > remaining:
                block = encoded[:remaining].decode("utf-8", errors="ignore")
                truncated = True
            output.append(block)
            remaining -= len(block.encode("utf-8"))
            exported += 1

    if not exported:
        output.append("No recent warning or error event metadata was found.")
    if truncated:
        output.append("[Log export truncated to protect VPS memory and download size.]")
    result = "\n".join(output).rstrip() + "\n"
    encoded = result.encode("utf-8")
    if len(encoded) > total_limit:
        result = encoded[:total_limit].decode("utf-8", errors="ignore")
    return result


def _format_redacted_console_log(events: str, line_limit: int = 500) -> str:
    """Render a readable, privacy-filtered mirror of Orinoco's structured stdout."""
    lines = [
        "Orinoco application console log (redacted)",
        "This is the application's structured stdout mirror, not the full Pterodactyl supervisor console.",
        "Free-form messages, prompts, replies, response bodies and tracebacks are deliberately omitted.",
        "",
    ]
    for line in events.splitlines():
        try:
            record = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        timestamp = record.get("timestamp", "unknown time")
        level = record.get("level", "INFO")
        logger = record.get("logger", "unknown")
        event_code = record.get("event_code", "event")
        request_id = record.get("request_id", "-")
        if not isinstance(timestamp, str) or not re.fullmatch(r"[0-9T:+.Z-]{1,40}", timestamp):
            timestamp = "unknown time"
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            level = "INFO"
        if not isinstance(logger, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", logger):
            logger = "unknown"
        if not isinstance(event_code, str) or not re.fullmatch(r"[a-z0-9_.-]{1,80}", event_code):
            event_code = "event"
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-f0-9]{32}|-", request_id):
            request_id = "-"
        detail = ""
        for key, output_key, pattern in (
            ("error_code", "error", r"[a-z0-9_.-]{1,64}"),
            ("failure_stage", "stage", r"[a-z0-9_.-]{1,64}"),
            ("stage", "stage", r"[a-z0-9_.-]{1,64}"),
            ("model", "model", r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}"),
        ):
            value = record.get(key)
            if isinstance(value, str) and re.fullmatch(pattern, value):
                detail += f" {output_key}={value}"
        correlation_id = record.get("correlation_id")
        if isinstance(correlation_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", correlation_id):
            detail += f" correlation_id={correlation_id}"
        if event_code == "hosting.power_permission_denied":
            required = record.get("required_permission")
            if isinstance(required, str) and required in {"control.start", "control.stop", "control.restart"}:
                detail += f" required={required}"
            owner_flag = record.get("owner_flag_value")
            if isinstance(owner_flag, bool):
                detail += f" owner={str(owner_flag).lower()}"
            for key, output_key in (
                ("permission_meta_present", "meta_present"),
                ("owner_flag_present", "owner_flag_present"),
                ("user_permissions_present", "permissions_present"),
                ("user_permissions_is_list", "permissions_is_list"),
            ):
                value = record.get(key)
                if isinstance(value, bool):
                    detail += f" {output_key}={str(value).lower()}"
            permission_count = record.get("user_permissions_count")
            if isinstance(permission_count, int) and not isinstance(permission_count, bool) and 0 <= permission_count <= 100:
                detail += f" permissions_count={permission_count}"
            granted = record.get("granted_permissions")
            if isinstance(granted, (list, tuple, set)):
                safe_granted = sorted(
                    item for item in granted
                    if isinstance(item, str) and item in {"control.start", "control.stop", "control.restart"}
                )
                if safe_granted:
                    detail += f" granted={','.join(safe_granted)}"
        http_status = record.get("http_status")
        if isinstance(http_status, int) and not isinstance(http_status, bool) and 100 <= http_status <= 599:
            detail += f" http_status={http_status}"
        lines.append(f"[{timestamp}] {level} {logger} ({event_code}) request_id={request_id}{detail}")
    return "\n".join(lines[:line_limit + 5]) + "\n"


async def build_support_bundle(snapshot_lines: int = 500) -> bytes:
    """Build a bounded in-memory ZIP with a selectable redacted app-console snapshot."""
    if snapshot_lines not in {500, 2000}:
        raise ValueError("Unsupported support bundle snapshot size.")
    report = await run_diagnostics()
    log_path = get_database_path().parent / "logs" / "orinoco.log"
    log_limit_bytes = 256 * 1024 if snapshot_lines == 500 else 1024 * 1024
    events, truncated = _safe_recent_log_events(
        log_path, limit_bytes=log_limit_bytes, line_limit=snapshot_lines
    )
    discord_log_path = log_path.parent / "discord-worker.log"
    discord_events, discord_truncated = _safe_recent_log_events(
        discord_log_path, limit_bytes=log_limit_bytes, line_limit=snapshot_lines
    )
    truncated = truncated or discord_truncated
    combined_events = "\n".join(
        part.rstrip("\n") for part in (events, discord_events) if part
    ) + ("\n" if events or discord_events else "")
    console_log = _format_redacted_console_log(combined_events, line_limit=snapshot_lines)
    created = datetime.now(timezone.utc).isoformat()
    manifest = {
        "created_at": created,
        "format_version": 2,
        "files": [
            "diagnostics.json",
            "logs/recent-events.jsonl",
            "logs/discord-worker-events.jsonl",
            "logs/recent-console.log",
            "manifest.json",
        ],
        "log_window_truncated": truncated,
        "console_log_scope": (
            f"Redacted mirror of Orinoco web and Discord-worker structured stdout; up to {snapshot_lines} lines requested. "
            "It does not include independent Pterodactyl supervisor, Ollama or llama-server output."
        ),
        "privacy": (
            "No conversations, prompts, replies, memories, documents, database files, "
            "environment values, credentials, free-form log messages or exception text are included. "
            "Only allowlisted operational fields and inference failure metadata are exported."
        ),
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("diagnostics.json", json.dumps(report, ensure_ascii=True, indent=2))
        archive.writestr("logs/recent-events.jsonl", events)
        archive.writestr("logs/discord-worker-events.jsonl", discord_events)
        archive.writestr("logs/recent-console.log", console_log)
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=True, indent=2))
    bundle = output.getvalue()
    if len(bundle) > 1536 * 1024:
        raise RuntimeError("The generated support bundle exceeded its size limit.")
    return bundle
