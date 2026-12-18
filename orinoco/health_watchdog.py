"""Independent, low-overhead watchdog for Orinoco's web and local dependencies.

Runs as a separate supervised process. It writes only bounded component states and
UTC timestamps; it never records request data, credentials or exception messages.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from orinoco.db import get_database_path
from orinoco.health import aggregate_health
from orinoco.heartbeats import read_expected_heartbeats
from orinoco.resources import get_cpu_capacity, get_resource_profile, read_cpu_usage_usec

DEFAULT_STATE_PATH = Path("/tmp/orinoco-health-watchdog.json")
MAX_STATE_BYTES = 32 * 1024
HISTORY_INTERVAL_SECONDS = 600
HISTORY_WINDOW_SECONDS = 24 * 60 * 60
MAX_HISTORY_POINTS = 144


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Prevent a loopback probe from following a redirect to a non-local host."""

    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


def _default_base_url() -> str:
    """Use the same internal port as the Pterodactyl-assigned web process."""
    raw_port = os.environ.get("SERVER_PORT", "8000").strip()
    try:
        port = int(raw_port)
    except ValueError:
        port = 8000
    if not 1 <= port <= 65535:
        port = 8000
    return f"http://127.0.0.1:{port}"


DEFAULT_BASE_URL = _default_base_url()


def _interval_seconds() -> int:
    """Return a bounded polling interval suitable for a small VPS."""
    try:
        value = int(os.environ.get("ORINOCO_HEALTH_INTERVAL_SECONDS", "30"))
    except ValueError:
        return 30
    return value if 10 <= value <= 300 else 30


def _state_path() -> Path:
    """Resolve the private runtime state file path."""
    raw = os.environ.get("ORINOCO_HEALTH_STATE_PATH", str(DEFAULT_STATE_PATH)).strip()
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError("Health state path must be absolute.")
    return path


def _observation(name: str, status: str, now: datetime) -> dict[str, str]:
    return {"name": name, "status": status, "observed_at": now.astimezone(timezone.utc).isoformat()}


def _http_json(url: str) -> tuple[int, dict[str, Any] | None]:
    """Fetch a loopback health endpoint with a strict timeout and response bound."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        response = opener.open(request, timeout=2.0)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        raw = response.read(4097)
        if len(raw) > 4096:
            return response.status, None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        return response.status, payload if isinstance(payload, dict) else None


def _check_database(path: Path) -> str:
    """Run a read-only SQLite quick_check without creating or migrating the DB."""
    try:
        if path.is_symlink() or not path.is_file():
            return "fail"
        uri = path.resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=1.0)
        try:
            row = connection.execute("PRAGMA quick_check(1)").fetchone()
        finally:
            connection.close()
        return "pass" if row and row[0] == "ok" else "fail"
    except (OSError, sqlite3.Error, ValueError):
        return "fail"


def _resource_observation(now: datetime) -> dict[str, Any]:
    """Report bounded cgroup CPU allocation and memory headroom when available."""
    observation: dict[str, Any] = {
        "name": "resources",
        "status": "pass",
        "observed_at": now.astimezone(timezone.utc).isoformat(),
    }
    try:
        profile = get_resource_profile()
    except Exception:
        observation["status"] = "warning"
        return observation

    cpu_count = getattr(profile, "cpu_count", None)
    if isinstance(cpu_count, int) and not isinstance(cpu_count, bool) and 1 <= cpu_count <= 4096:
        observation["cpu_count"] = cpu_count
        observation["cpu_capacity"] = get_cpu_capacity()
    else:
        observation["status"] = "warning"

    memory_limit = getattr(profile, "memory_limit_bytes", None)
    memory_current = getattr(profile, "memory_current_bytes", None)
    memory_available = getattr(profile, "memory_available_bytes", None)
    valid_memory = (
        isinstance(memory_limit, int) and not isinstance(memory_limit, bool)
        and 0 < memory_limit <= (1 << 60)
        and isinstance(memory_current, int) and not isinstance(memory_current, bool)
        and 0 <= memory_current <= (1 << 60)
        and isinstance(memory_available, int) and not isinstance(memory_available, bool)
        and 0 <= memory_available <= (1 << 60)
    )
    if valid_memory:
        observation.update({
            "memory_limit_bytes": memory_limit,
            "memory_current_bytes": memory_current,
            "memory_available_bytes": memory_available,
        })
        warning_threshold = max(256 * 1024 * 1024, memory_limit // 10)
        if memory_available < warning_threshold:
            observation["status"] = "warning"
    return observation



class _CpuUsageSampler:
    """Calculate bounded container CPU utilisation from consecutive cgroup counters."""

    def __init__(self) -> None:
        self._previous_usage_usec: int | None = None
        self._previous_monotonic: float | None = None

    def sample(
        self,
        *,
        cpu_capacity: float,
        monotonic_now: float | None = None,
    ) -> float | None:
        """Return percent of allocated CPU capacity, or None until a valid delta exists."""
        current_usage = read_cpu_usage_usec()
        current_time = time.monotonic() if monotonic_now is None else monotonic_now
        previous_usage = self._previous_usage_usec
        previous_time = self._previous_monotonic
        self._previous_usage_usec = current_usage
        self._previous_monotonic = current_time

        if (
            not isinstance(current_usage, int)
            or isinstance(current_usage, bool)
            or current_usage < 0
            or not isinstance(cpu_capacity, (int, float))
            or isinstance(cpu_capacity, bool)
            or not 0.01 <= cpu_capacity <= 4096
            or previous_usage is None
            or previous_time is None
        ):
            return None

        elapsed = current_time - previous_time
        delta = current_usage - previous_usage
        if elapsed < 1.0 or elapsed > 3600 or delta < 0:
            return None
        capacity_usec = elapsed * cpu_capacity * 1_000_000
        if capacity_usec <= 0:
            return None
        # A brief cgroup burst can exceed nominal quota; cap the display at 100%.
        return round(min(100.0, max(0.0, delta / capacity_usec * 100.0)), 1)



def collect_observations(
    *,
    base_url: str = DEFAULT_BASE_URL,
    database_path: Path | None = None,
    now: datetime | None = None,
    cpu_sampler: _CpuUsageSampler | None = None,
    monotonic_now: float | None = None,
) -> list[dict[str, Any]]:
    """Collect a small set of read-only checks; no check can mutate customer systems."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must include a timezone")
    parsed_url = urlsplit(base_url)
    if (
        parsed_url.scheme != "http"
        or parsed_url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed_url.username is not None
        or parsed_url.password is not None
        or parsed_url.query
        or parsed_url.fragment
        or parsed_url.path not in {"", "/"}
    ):
        raise ValueError("The watchdog may only call a loopback HTTP endpoint.")

    observations: list[dict[str, Any]] = []
    try:
        code, payload = _http_json(f"{base_url.rstrip('/')}/healthz")
        alive = code == 200 and payload is not None and payload.get("status") == "ok" and payload.get("service") == "orinoco"
        observations.append(_observation("web", "pass" if alive else "fail", current))
    except (OSError, ValueError, TimeoutError):
        observations.append(_observation("web", "fail", current))

    try:
        code, payload = _http_json(f"{base_url.rstrip('/')}/readyz")
        ready = code == 200 and payload is not None and payload.get("status") == "ready"
        observations.append(_observation("model_readiness", "pass" if ready else "warning", current))
    except (OSError, ValueError, TimeoutError):
        observations.append(_observation("model_readiness", "warning", current))

    db_path = database_path or get_database_path()
    observations.append(_observation("database", _check_database(db_path), current))
    resource_observation = _resource_observation(current)
    if cpu_sampler is not None:
        cpu_percent = cpu_sampler.sample(
            cpu_capacity=get_cpu_capacity(),
            monotonic_now=monotonic_now,
        )
        if cpu_percent is not None:
            resource_observation["cpu_usage_percent"] = cpu_percent
    observations.append(resource_observation)

    try:
        usage = shutil.disk_usage(db_path.parent if db_path.parent.exists() else db_path.parent.parent)
        disk_status = "pass" if usage.free >= 512 * 1024 * 1024 else "warning"
    except OSError:
        disk_status = "warning"
    observations.append(_observation("disk_space", disk_status, current))
    observations.extend(read_expected_heartbeats(now=current))
    return observations


def _read_previous_history(target: Path) -> list[dict[str, Any]]:
    """Read only the bounded resource-history list from an existing safe state file."""
    try:
        metadata = target.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
            return []
        descriptor = os.open(
            target,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
        )
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_STATE_BYTES:
                return []
            raw = os.read(descriptor, MAX_STATE_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_STATE_BYTES:
            return []
        payload = json.loads(raw.decode("utf-8"))
        history = payload.get("resource_history") if isinstance(payload, dict) else None
        if not isinstance(history, list):
            return []
        return history[-MAX_HISTORY_POINTS:]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return []


def _history_sample(observations: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Extract a strictly allowlisted, numeric resource sample."""
    resource = next(
        (item for item in observations[:20] if isinstance(item, dict) and item.get("name") == "resources"),
        None,
    )
    if resource is None:
        return None
    timestamp = resource.get("observed_at")
    if not isinstance(timestamp, str) or len(timestamp) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    sample: dict[str, Any] = {"observed_at": parsed.astimezone(timezone.utc).isoformat()}
    bounds = {
        "cpu_usage_percent": (float, 0, 100),
        "cpu_capacity": (float, 0.01, 4096),
        "memory_current_bytes": (int, 0, 1 << 60),
        "memory_limit_bytes": (int, 1, 1 << 60),
        "memory_available_bytes": (int, 0, 1 << 60),
    }
    for key, (kind, lower, upper) in bounds.items():
        value = resource.get(key)
        if (
            isinstance(value, kind)
            and not isinstance(value, bool)
            and lower <= value <= upper
        ):
            sample[key] = round(float(value), 2) if kind is float else value
    return sample if len(sample) > 1 else None


def _append_resource_history(
    previous: list[dict[str, Any]],
    sample: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Keep one bounded sample per ten-minute interval for the last 24 hours."""
    history: list[dict[str, Any]] = []
    for item in previous[-MAX_HISTORY_POINTS:]:
        if not isinstance(item, dict):
            continue
        timestamp = item.get("observed_at")
        if not isinstance(timestamp, str) or len(timestamp) > 64:
            continue
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            continue
        cleaned = _history_sample([{"name": "resources", **item}])
        if cleaned is not None:
            history.append(cleaned)
    history.sort(key=lambda item: datetime.fromisoformat(item["observed_at"]).timestamp())
    if sample is not None:
        sample_time = datetime.fromisoformat(sample["observed_at"])
        cutoff = sample_time.timestamp() - HISTORY_WINDOW_SECONDS
        history = [
            item for item in history
            if cutoff <= datetime.fromisoformat(item["observed_at"]).timestamp() <= sample_time.timestamp()
        ]
        last_time = datetime.fromisoformat(history[-1]["observed_at"]) if history else None
        if last_time is None or (sample_time - last_time).total_seconds() >= HISTORY_INTERVAL_SECONDS:
            history.append(sample)
    return history[-MAX_HISTORY_POINTS:]


def write_state(observations: list[dict[str, Any]], path: Path | None = None) -> None:
    """Atomically persist a small, owner-only state file without following symlinks."""
    target = path or _state_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if target.is_symlink():
        raise OSError("Health state path must not be a symbolic link.")
    sample = _history_sample(observations)
    history = _append_resource_history(_read_previous_history(target), sample)
    payload = json.dumps(
        {"observations": observations[:20], "resource_history": history},
        separators=(",", ":"),
    ).encode("utf-8")
    if len(payload) > MAX_STATE_BYTES:
        raise ValueError("Health state exceeded its size limit.")
    descriptor, temporary_name = tempfile.mkstemp(prefix=".orinoco-health-", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if target.is_symlink():
            raise OSError("Health state path must not be a symbolic link.")
        os.replace(temporary, target)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def read_health_state(path: Path | None = None, *, now: datetime | None = None) -> dict[str, Any]:
    """Return a fresh aggregated view; missing, unsafe or stale files are unknown."""
    target = path or _state_path()
    try:
        metadata = target.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
            return aggregate_health([], now=now)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
        descriptor = os.open(target, flags)
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_STATE_BYTES:
                return aggregate_health([], now=now)
            raw = os.read(descriptor, MAX_STATE_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_STATE_BYTES:
            return aggregate_health([], now=now)
        payload = json.loads(raw.decode("utf-8"))
        observations = payload.get("observations") if isinstance(payload, dict) else None
        if not isinstance(observations, list):
            observations = []
        report = aggregate_health(observations, now=now, max_age_seconds=90)
        history = payload.get("resource_history") if isinstance(payload, dict) else None
        if isinstance(history, list):
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None or current.utcoffset() is None:
                raise ValueError("now must include a timezone")
            cutoff = current.astimezone(timezone.utc).timestamp() - HISTORY_WINDOW_SECONDS
            cleaned = _append_resource_history(history, None)
            report["resource_history"] = [
                item for item in cleaned
                if datetime.fromisoformat(item["observed_at"]).timestamp() >= cutoff
                and datetime.fromisoformat(item["observed_at"]).timestamp() <= current.timestamp()
            ][-MAX_HISTORY_POINTS:]
        else:
            report["resource_history"] = []
        return report
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return aggregate_health([], now=now)


def main() -> None:
    """Run forever under Supervisor; failures are retried and never expose details."""
    interval = _interval_seconds()
    cpu_sampler = _CpuUsageSampler()
    base_url = os.environ.get("ORINOCO_HEALTH_BASE_URL", "").strip() or _default_base_url()
    while True:
        try:
            observations = collect_observations(base_url=base_url, cpu_sampler=cpu_sampler)
            write_state(observations)
            summary = aggregate_health(observations)
            print(
                f"Orinoco health watchdog: {summary['status']} "
                f"({len(summary['components'])} checks)",
                flush=True,
            )
        except Exception as exc:
            # Do not print exception text; it may contain paths or environment data.
            print(f"Orinoco health watchdog check failed ({type(exc).__name__})", flush=True)
        time.sleep(interval)


if __name__ == "__main__":
    main()
