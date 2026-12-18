"""Container-aware CPU and memory discovery for safe local inference defaults."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath


CGROUP_ROOT = Path("/sys/fs/cgroup")
PROC_CGROUP = Path("/proc/self/cgroup")
PROC_MOUNTINFO = Path("/proc/self/mountinfo")


@dataclass(frozen=True)
class ResourceProfile:
    """The CPU and memory limits visible to the Orinoco container."""

    cpu_count: int
    memory_limit_bytes: int | None
    memory_current_bytes: int | None

    @property
    def memory_available_bytes(self) -> int | None:
        """Return remaining cgroup memory when both limit and usage are known."""
        if self.memory_limit_bytes is None or self.memory_current_bytes is None:
            return None
        return max(0, self.memory_limit_bytes - self.memory_current_bytes)

    def as_dict(self) -> dict[str, int | None]:
        """Return safe, serialisable resource metadata for local diagnostics."""
        return asdict(self) | {"memory_available_bytes": self.memory_available_bytes}


def parse_cpuset(value: str) -> int | None:
    """Count CPUs in Linux cpuset syntax, such as '0-3,6'; reject malformed input."""
    value = value.strip()
    if not value:
        return None
    cpus: set[int] = set()
    try:
        for part in value.split(","):
            if "-" in part:
                start_text, end_text = part.split("-", 1)
                start, end = int(start_text), int(end_text)
                if start < 0 or end < start or end - start > 4096:
                    return None
                cpus.update(range(start, end + 1))
            else:
                cpu = int(part)
                if cpu < 0:
                    return None
                cpus.add(cpu)
    except ValueError:
        return None
    return len(cpus) or None


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None


def _positive_int(value: str | None) -> int | None:
    if value is None or not value.isdigit():
        return None
    parsed = int(value)
    return parsed if parsed > 0 else None


def _nonnegative_int(value: str | None) -> int | None:
    if value is None or not value.isdigit():
        return None
    return int(value)


def _cpu_quota_count(root: Path) -> int | None:
    """Read cgroup v2 or v1 CPU quota and round down to avoid oversubscription."""
    fields = (_read(root / "cpu.max") or "").split()
    if len(fields) == 2 and fields[0] != "max":
        quota, period = _positive_int(fields[0]), _positive_int(fields[1])
        if quota is not None and period is not None:
            return max(1, quota // period)

    quota = _read(root / "cpu" / "cpu.cfs_quota_us")
    period = _read(root / "cpu" / "cpu.cfs_period_us")
    if quota is not None and quota.isdigit() and int(quota) > 0:
        period_value = _positive_int(period)
        if period_value is not None:
            return max(1, int(quota) // period_value)
    return None


def _cgroup_memory_roots(
    root: Path,
    *,
    proc_cgroup_path: Path | None,
    mountinfo_path: Path | None,
) -> list[Path]:
    """Resolve this process's cgroup directory, including non-root mount layouts.

    Container runtimes normally mount the process cgroup at /sys/fs/cgroup, but
    some expose a hierarchy whose process membership is below that mount. Use
    /proc/self/cgroup and mountinfo to find that directory without assuming a
    particular Docker, systemd or Pterodactyl layout. The supplied root remains
    first for compatibility with cgroup-namespace mounts and existing tests.
    """
    candidates = [root]
    memberships: dict[str, str] = {}
    if proc_cgroup_path is not None:
        for line in (_read(proc_cgroup_path) or "").splitlines():
            fields = line.split(":", 2)
            if len(fields) != 3 or not fields[2].startswith("/"):
                continue
            controllers = fields[1].split(",") if fields[1] else []
            if not controllers:
                memberships["cgroup2"] = fields[2]
            elif "memory" in controllers:
                memberships["cgroup"] = fields[2]

    # A cgroup namespace can make the membership path directly relative to the
    # mounted root even when mountinfo is unavailable.
    for membership in memberships.values():
        relative = PurePosixPath(membership).relative_to("/")
        candidates.append(root.joinpath(*relative.parts))

    if mountinfo_path is not None and memberships:
        for line in (_read(mountinfo_path) or "").splitlines():
            sections = line.split(" - ", 1)
            if len(sections) != 2:
                continue
            mount_fields = sections[0].split()
            filesystem_fields = sections[1].split()
            if len(mount_fields) < 5 or len(filesystem_fields) < 3:
                continue
            filesystem = filesystem_fields[0]
            if filesystem not in memberships:
                continue
            if filesystem == "cgroup" and "memory" not in filesystem_fields[2].split(","):
                continue
            membership = PurePosixPath(memberships[filesystem])
            mount_root = PurePosixPath(mount_fields[3])
            try:
                relative = membership.relative_to(mount_root)
            except ValueError:
                continue
            mountpoint = Path(mount_fields[4])
            candidates.append(mountpoint.joinpath(*relative.parts))

    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def _memory_values(root: Path) -> tuple[int | None, int | None]:
    """Read cgroup v2 or v1 memory limit and current usage, ignoring unlimited sentinels."""
    limit = _positive_int(_read(root / "memory.max"))
    current = _nonnegative_int(_read(root / "memory.current"))
    if limit is not None and limit < (1 << 60):
        return limit, current

    # A resolved v1 memory-controller mount exposes these files directly.
    limit = _positive_int(_read(root / "memory.limit_in_bytes"))
    current = _nonnegative_int(_read(root / "memory.usage_in_bytes"))
    if limit is not None and limit < (1 << 60):
        return limit, current

    # Retain support for older layouts where controllers are nested below root.
    limit = _positive_int(_read(root / "memory" / "memory.limit_in_bytes"))
    current = _nonnegative_int(_read(root / "memory" / "memory.usage_in_bytes"))
    if limit is not None and limit < (1 << 60):
        return limit, current
    return None, None





def _cgroup_cpu_roots(
    root: Path,
    *,
    proc_cgroup_path: Path = PROC_CGROUP,
    mountinfo_path: Path = PROC_MOUNTINFO,
) -> list[Path]:
    """Resolve cgroup CPU accounting/controller paths for v1 and v2 layouts."""
    candidates = [root]
    memberships: list[tuple[str, set[str]]] = []
    for line in (_read(proc_cgroup_path) or "").splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3 or not fields[2].startswith("/"):
            continue
        controllers = set(fields[1].split(",")) if fields[1] else set()
        if not controllers or controllers.intersection({"cpu", "cpuacct", "cpuset"}):
            memberships.append((fields[2], controllers))
            relative = PurePosixPath(fields[2]).relative_to("/")
            candidates.append(root.joinpath(*relative.parts))

    if memberships:
        for line in (_read(mountinfo_path) or "").splitlines():
            sections = line.split(" - ", 1)
            if len(sections) != 2:
                continue
            mount_fields = sections[0].split()
            filesystem_fields = sections[1].split()
            if len(mount_fields) < 5 or len(filesystem_fields) < 3:
                continue
            filesystem = filesystem_fields[0]
            if filesystem == "cgroup2":
                matching = [path for path, controllers in memberships if not controllers]
            elif filesystem == "cgroup":
                mounted = set(filesystem_fields[2].split(","))
                if not mounted.intersection({"cpu", "cpuacct", "cpuset"}):
                    continue
                matching = [
                    path for path, controllers in memberships
                    if controllers and controllers.intersection(mounted)
                ]
            else:
                continue
            mount_root = PurePosixPath(mount_fields[3])
            mountpoint = Path(mount_fields[4])
            for membership in matching:
                try:
                    relative = PurePosixPath(membership).relative_to(mount_root)
                except ValueError:
                    continue
                candidates.append(mountpoint.joinpath(*relative.parts))

    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        if str(candidate) not in seen:
            seen.add(str(candidate))
            unique.append(candidate)
    return unique



def get_cpu_capacity(
    cgroup_root: Path = CGROUP_ROOT,
    *,
    host_cpu_count: int | None = None,
    affinity_cpu_count: int | None = None,
    proc_cgroup_path: Path = PROC_CGROUP,
    mountinfo_path: Path = PROC_MOUNTINFO,
) -> float:
    """Return effective CPU capacity, preserving fractional cgroup quotas."""
    limits = [float(max(1, host_cpu_count or os.cpu_count() or 1))]
    if affinity_cpu_count is None:
        try:
            affinity_cpu_count = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            affinity_cpu_count = None
    if affinity_cpu_count:
        limits.append(float(affinity_cpu_count))

    for cpu_root in _cgroup_cpu_roots(
        cgroup_root,
        proc_cgroup_path=proc_cgroup_path,
        mountinfo_path=mountinfo_path,
    ):
        cpuset_text = _read(cpu_root / "cpuset.cpus.effective")
        if cpuset_text is None:
            cpuset_text = _read(cpu_root / "cpuset.cpus")
        if cpuset_text is None:
            cpuset_text = _read(cpu_root / "cpuset" / "cpuset.cpus")
        cpuset_count = parse_cpuset(cpuset_text) if cpuset_text is not None else None
        if cpuset_count is not None:
            limits.append(float(cpuset_count))

        quota_fields = (_read(cpu_root / "cpu.max") or "").split()
        if len(quota_fields) == 2 and quota_fields[0] != "max":
            quota = _positive_int(quota_fields[0])
            period = _positive_int(quota_fields[1])
            if quota is not None and period is not None:
                limits.append(quota / period)
        else:
            quota = _read(cpu_root / "cpu.cfs_quota_us")
            period = _positive_int(_read(cpu_root / "cpu.cfs_period_us"))
            if quota is not None and quota.isdigit() and int(quota) > 0 and period is not None:
                limits.append(int(quota) / period)
    return max(0.01, min(limits))



def read_cpu_usage_usec(
    cgroup_root: Path = CGROUP_ROOT,
    *,
    proc_cgroup_path: Path = PROC_CGROUP,
    mountinfo_path: Path = PROC_MOUNTINFO,
) -> int | None:
    """Read cumulative cgroup CPU time in microseconds (v2 or v1).

    The counter is monotonic for the lifetime of the cgroup. It is intentionally
    sampled by the watchdog rather than cached here so each sample is fresh.
    """
    for cpu_root in _cgroup_cpu_roots(
        cgroup_root,
        proc_cgroup_path=proc_cgroup_path,
        mountinfo_path=mountinfo_path,
    ):
        # cgroup v2 reports usage_usec in cpu.stat.
        cpu_stat = _read(cpu_root / "cpu.stat")
        if cpu_stat is not None:
            for line in cpu_stat.splitlines():
                fields = line.split()
                if len(fields) == 2 and fields[0] == "usage_usec":
                    return _nonnegative_int(fields[1])

        # cgroup v1 cpuacct.usage is nanoseconds.
        for path in (
            cpu_root / "cpuacct.usage",
            cpu_root / "cpuacct" / "cpuacct.usage",
        ):
            value = _nonnegative_int(_read(path))
            if value is not None:
                return value // 1000
    return None


def detect_resources(
    *,
    cgroup_root: Path = CGROUP_ROOT,
    host_cpu_count: int | None = None,
    affinity_cpu_count: int | None = None,
    proc_cgroup_path: Path | None = None,
    mountinfo_path: Path | None = None,
) -> ResourceProfile:
    """Detect effective CPUs and cgroup memory without assuming host resources are available."""
    host_count = max(1, host_cpu_count or os.cpu_count() or 1)
    limits = [host_count]

    if affinity_cpu_count is None:
        try:
            affinity_cpu_count = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            affinity_cpu_count = None
    if affinity_cpu_count is not None and affinity_cpu_count > 0:
        limits.append(affinity_cpu_count)

    cpuset_text = _read(cgroup_root / "cpuset.cpus.effective")
    if cpuset_text is None:
        cpuset_text = _read(cgroup_root / "cpuset" / "cpuset.cpus")
    cpuset_count = parse_cpuset(cpuset_text) if cpuset_text is not None else None
    if cpuset_count is not None:
        limits.append(cpuset_count)

    quota_count = _cpu_quota_count(cgroup_root)
    if quota_count is not None:
        limits.append(quota_count)

    # Resolve proc metadata only for the real system cgroup root by default.
    # Tests and callers using a synthetic root can inject matching proc files.
    if cgroup_root == CGROUP_ROOT:
        proc_cgroup_path = proc_cgroup_path or PROC_CGROUP
        mountinfo_path = mountinfo_path or PROC_MOUNTINFO
    memory_limit = memory_current = None
    for memory_root in _cgroup_memory_roots(
        cgroup_root,
        proc_cgroup_path=proc_cgroup_path,
        mountinfo_path=mountinfo_path,
    ):
        memory_limit, memory_current = _memory_values(memory_root)
        if memory_limit is not None:
            break

    return ResourceProfile(
        cpu_count=max(1, min(limits)),
        memory_limit_bytes=memory_limit,
        memory_current_bytes=memory_current,
    )


@lru_cache(maxsize=1)
def get_resource_profile() -> ResourceProfile:
    """Cache the container resource profile once per application process."""
    return detect_resources()


def resolve_ai_threads(
    profile: ResourceProfile | None = None,
    *,
    configured: str | None = None,
) -> int:
    """Resolve AI_THREADS, reserving one detected CPU for app/background work by default."""
    selected = os.environ.get("AI_THREADS", "0") if configured is None else configured
    if not selected.isdigit() or int(selected) > 64:
        raise ValueError("AI_THREADS must be an integer between 0 and 64.")
    requested = int(selected)
    detected = (profile or get_resource_profile()).cpu_count
    # Ollama can otherwise occupy every allocated CPU during generation. Leave
    # one logical CPU available for FastAPI, Discord and supervised workers;
    # on a single-CPU container, inference still gets its one available CPU.
    default_threads = max(1, detected - 1)
    return default_threads if requested == 0 else min(requested, detected)
