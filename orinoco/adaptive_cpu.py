"""Adaptive, cgroup-aware CPU thread selection for local inference."""

from __future__ import annotations

import os
import time
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path


CGROUP_ROOT = Path("/sys/fs/cgroup")


def read_cpu_usage_seconds(root: Path = CGROUP_ROOT) -> float | None:
    """Read cumulative cgroup CPU time (v2 or v1), without exposing host details."""
    try:
        for line in (root / "cpu.stat").read_text(encoding="ascii").splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[0] == "usage_usec":
                value = int(fields[1])
                return value / 1_000_000 if value >= 0 else None
    except (OSError, ValueError):
        pass
    try:
        value = int((root / "cpuacct" / "cpuacct.usage").read_text(encoding="ascii").strip())
        return value / 1_000_000_000 if value >= 0 else None
    except (OSError, ValueError):
        return None


@dataclass(frozen=True)
class CpuSample:
    usage_seconds: float | None
    wall_time: float


class AdaptiveCpuController:
    """Adjust inference threads between requests using recent cgroup CPU pressure."""

    def __init__(
        self,
        cpu_count: int,
        *,
        configured_threads: str | None = None,
        mode: str | None = None,
        cgroup_root: Path = CGROUP_ROOT,
    ) -> None:
        self.cpu_count = max(1, int(cpu_count))
        self.cgroup_root = cgroup_root
        if mode is None:
            from orinoco.runtime_settings import get_runtime_setting
            mode = str(get_runtime_setting("ai.cpu_mode"))
        self.mode = mode.strip().lower()
        if self.mode not in {"auto", "conservative", "performance"}:
            self.mode = "conservative"
        selected = os.environ.get("AI_THREADS", "0") if configured_threads is None else configured_threads
        if not selected.isdigit() or int(selected) > 64:
            raise ValueError("AI_THREADS must be an integer between 0 and 64.")
        self.manual_threads = min(int(selected), self.cpu_count) if int(selected) > 0 else None
        if self.mode == "conservative":
            self.maximum_threads = max(1, self.cpu_count - 1)
        else:
            self.maximum_threads = self.cpu_count
        self.minimum_threads = 1
        initial_threads = self.maximum_threads if self.mode == "performance" else max(1, self.cpu_count - 1)
        self.threads = self.manual_threads or initial_threads
        self._low_samples = 0
        self._high_samples = 0
        self.last_cpu_percent: float | None = None
        self._high_cpu_samples = 0
        self._high_cpu_latched = False
        self._high_cpu_warning_pending = False

    @property
    def automatic(self) -> bool:
        return self.manual_threads is None and self.mode != "conservative"

    def consume_high_cpu_warning(self) -> bool:
        """Return true once per sustained high-CPU period, avoiding log floods."""
        pending = self._high_cpu_warning_pending
        self._high_cpu_warning_pending = False
        return pending

    def begin_request(self) -> CpuSample:
        """Capture counters immediately before a generation starts."""
        return CpuSample(read_cpu_usage_seconds(self.cgroup_root), time.monotonic())

    def finish_request(self, sample: CpuSample) -> int:
        """Update the next request's thread budget; the active request is untouched."""
        current_usage = read_cpu_usage_seconds(self.cgroup_root)
        elapsed = max(0.0, time.monotonic() - sample.wall_time)
        if (
            sample.usage_seconds is None
            or current_usage is None
            or elapsed < 0.1
            or current_usage < sample.usage_seconds
        ):
            return self.threads

        # CPU time is summed across processes. Divide by the container's effective
        # CPU allocation to express pressure as a percentage of its quota.
        used = current_usage - sample.usage_seconds
        pressure = min(1.0, max(0.0, used / (elapsed * self.cpu_count)))
        self.last_cpu_percent = round(pressure * 100, 1)
        if self.last_cpu_percent >= 90.0:
            self._high_cpu_samples += 1
            if self._high_cpu_samples >= 2 and not self._high_cpu_latched:
                self._high_cpu_warning_pending = True
                self._high_cpu_latched = True
        else:
            self._high_cpu_samples = 0
            if self.last_cpu_percent < 80.0:
                self._high_cpu_latched = False

        # Fixed/manual and conservative policies still measure pressure for diagnostics;
        # only automatic policies are allowed to change their thread budget.
        if not self.automatic:
            return self.threads

        if self.threads < self.maximum_threads:
            low_threshold = min(0.95, (self.threads + 0.25) / self.cpu_count)
            self._low_samples = self._low_samples + 1 if pressure < low_threshold else 0
        else:
            self._low_samples = 0

        high_threshold = min(0.99, max(0.5, (self.threads + 0.75) / self.cpu_count))
        self._high_samples = self._high_samples + 1 if pressure >= high_threshold else 0

        # Hysteresis prevents thread counts bouncing after a single busy request.
        if self._high_samples >= 3 and self.threads > self.minimum_threads:
            self.threads -= 1
            self._high_samples = 0
            self._low_samples = 0
        elif self._low_samples >= 3 and self.threads < self.maximum_threads:
            self.threads += 1
            self._low_samples = 0
            self._high_samples = 0
        return self.threads


@lru_cache(maxsize=8)
def get_shared_adaptive_cpu_controller(
    cpu_count: int,
    configured_threads: str,
    mode: str,
) -> AdaptiveCpuController:
    """Reuse one controller per process/configuration so adaptation spans chat turns.

    OllamaClient instances are short-lived, but CPU pressure and hysteresis must
    accumulate across requests. The bounded cache also creates a fresh controller
    when the administrator changes the effective CPU/thread policy after restart.
    """
    return AdaptiveCpuController(
        cpu_count,
        configured_threads=configured_threads,
        mode=mode,
    )

