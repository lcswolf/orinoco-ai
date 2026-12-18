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



def _backup_cycle_observation(now: datetime) -> dict[str, Any] | None:
    """Report daily backup completion without exposing stored error text or paths."""
    from orinoco.runtime_settings import get_runtime_setting

    try:
        if not bool(get_runtime_setting("backups.enabled")):
            return None
    except Exception:
        return {
            "name": "backup_cycle",
            "status": "unknown",
            "observed_at": now.astimezone(timezone.utc).isoformat(),
        }

    backup_root = Path(
        os.environ.get("ORINOCO_BACKUP_PATH", "/home/container/data/backups")
    ).expanduser()
    state_path = backup_root / ".scheduler-status.json"
    observation: dict[str, Any] = {
        "name": "backup_cycle",
        "status": "unknown",
        "observed_at": now.astimezone(timezone.utc).isoformat(),
    }
    try:
        if backup_root.is_symlink():
            return observation
        metadata = state_path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 8192:
            return observation
        descriptor = os.open(
            state_path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
        )
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > 8192:
                return observation
            raw = os.read(descriptor, 8193)
        finally:
            os.close(descriptor)
        if len(raw) > 8192:
            return observation
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            return observation

        def parse_utc(value: object) -> datetime | None:
            if not isinstance(value, str) or len(value) > 64:
                return None
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                return None
            return parsed.astimezone(timezone.utc)

        current = now.astimezone(timezone.utc)
        success = parse_utc(payload.get("last_success_at"))
        attempt = parse_utc(payload.get("last_attempt_at"))
        if success is not None and success <= current:
            age = max(0, int((current - success).total_seconds()))
            if age <= 365 * 24 * 60 * 60:
                observation["last_success_age_seconds"] = age
        if attempt is not None and attempt <= current:
            age = max(0, int((current - attempt).total_seconds()))
            if age <= 365 * 24 * 60 * 60:
                observation["last_attempt_age_seconds"] = age

        if payload.get("last_error") or (
            attempt is not None and (success is None or attempt > success)
        ):
            observation["status"] = "warning"
        elif success is not None and success <= current:
            observation["status"] = (
                "pass" if (current - success).total_seconds() <= 36 * 60 * 60 else "warning"
            )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        # Missing or unreadable progress is unknown, never a false success.
        pass
    return observation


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
    backup_cycle = _backup_cycle_observation(current)
    if backup_cycle is not None:
        observations.append(backup_cycle)

    try:
        usage = shutil.disk_usage(db_path.parent if db_path.parent.exists() else db_path.parent.parent)
        disk_status = "pass" if usage.free >= 512 * 1024 * 1024 else "warning"
    except OSError:
        disk_status = "warning"
    observations.append(_observation("disk_space", disk_status, current))
    observations.extend(read_expected_heartbeats(now=current))
    return observations


def _read_previous_state(target: Path) -> dict[str, Any]:
    """Read prior watchdog state without following links or trusting arbitrary fields."""
    try:
        metadata = target.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
            return {}
        descriptor = os.open(
            target,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0),
        )
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_STATE_BYTES:
                return {}
            raw = os.read(descriptor, MAX_STATE_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_STATE_BYTES:
            return {}
        payload = json.loads(raw.decode("utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return {}


def _track_worker_processes(
    observations: list[dict[str, Any]],
    previous: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    """Track process identity changes in a bounded 15-minute restart window."""
    prior_history = previous.get("worker_processes")
    history = dict(prior_history) if isinstance(prior_history, dict) else {}
    current = now.astimezone(timezone.utc)
    for item in observations[:20]:
        name = item.get("name")
        if not isinstance(name, str) or not name.startswith("worker.") or len(name) > 64:
            continue
        started_raw = item.get("process_started_at")
        if not isinstance(started_raw, str) or len(started_raw) > 64:
            continue
        try:
            started = datetime.fromisoformat(started_raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if started.tzinfo is None or started.utcoffset() is None:
            continue
        started = started.astimezone(timezone.utc)
        if started > current:
            continue
        prior = history.get(name)
        prior_start = None
        restart_times: list[str] = []
        if isinstance(prior, dict):
            raw_prior_start = prior.get("process_started_at")
            if isinstance(raw_prior_start, str):
                try:
                    prior_start = datetime.fromisoformat(raw_prior_start.replace("Z", "+00:00"))
                    if prior_start.tzinfo is not None:
                        prior_start = prior_start.astimezone(timezone.utc)
                    else:
                        prior_start = None
                except ValueError:
                    prior_start = None
            raw_times = prior.get("restart_timestamps")
            if isinstance(raw_times, list):
                restart_times = [value for value in raw_times[-32:] if isinstance(value, str) and len(value) <= 64]
        if prior_start is not None and started > prior_start:
            restart_times.append(current.isoformat())
        cutoff = current.timestamp() - 900
        valid_times: list[str] = []
        for value in restart_times[-32:]:
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is not None and parsed.timestamp() >= cutoff and parsed <= current:
                    valid_times.append(parsed.astimezone(timezone.utc).isoformat())
            except ValueError:
                continue
        restart_count = len(valid_times)
        item["restart_count_15m"] = restart_count
        item["stable_seconds"] = max(0, int((current - started).total_seconds()))
        if restart_count >= 3 and item.get("status") == "pass":
            item["status"] = "warning"
        history[name] = {
            "process_started_at": started.isoformat(),
            "restart_timestamps": valid_times[-32:],
        }
    return {name: value for name, value in list(history.items())[-10:] if isinstance(name, str) and isinstance(value, dict)}


HISTORY_INTERVAL_SECONDS = 600
HISTORY_WINDOW_SECONDS = 24 * 60 * 60
MAX_HISTORY_POINTS = 144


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
        cleaned = _history_sample([{**item, "name": "resources"}])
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


def write_state(
    observations: list[dict[str, Any]],
    path: Path | None = None,
    *,
    now: datetime | None = None,
) -> None:
    """Atomically persist health and bounded worker restart history."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must include a timezone.")
    target = path or _state_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if target.is_symlink():
        raise OSError("Health state path must not be a symbolic link.")
    previous = _read_previous_state(target)
    worker_history = _track_worker_processes(observations, previous, current)
    sample = _history_sample(observations)
    previous_history = previous.get("resource_history")
    resource_history = _append_resource_history(
        previous_history if isinstance(previous_history, list) else [],
        sample,
    )
    payload = json.dumps(
        {
            "observations": observations[:20],
            "worker_processes": worker_history,
            "resource_history": resource_history,
        },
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
            try:
                from orinoco.db import get_database_path
                from orinoco.health_alerts import sync_health_alerts

                sync_health_alerts(observations, database_path=get_database_path())
            except Exception as exc:
                # Alert persistence must not stop health collection or expose DB details.
                print(f"Orinoco health alert sync failed ({type(exc).__name__})", flush=True)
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
