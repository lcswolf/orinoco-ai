"""Validation and threshold evaluation for infrastructure node resources.

This module evaluates telemetry supplied by an enrolled node agent. It does
not collect host metrics or perform remediation.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import math


class ResourceStatus(StrEnum):
    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ResourceThreshold:
    warning: float
    critical: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.warning) and math.isfinite(self.critical)):
            raise ValueError("Resource thresholds must be finite.")
        if not 0 <= self.warning < self.critical <= 100:
            raise ValueError("Thresholds must satisfy 0 <= warning < critical <= 100.")


@dataclass(frozen=True, slots=True)
class ResourceSample:
    """One agent-reported sample; percentages are in the range 0..100.

    load_per_cpu is the 1-minute load average divided by logical CPU count.
    Network counters are cumulative byte/error counters, not rates.
    """
    cpu_percent: float | None = None
    memory_percent: float | None = None
    swap_percent: float | None = None
    disk_percent: float | None = None
    inode_percent: float | None = None
    load_per_cpu: float | None = None
    network_rx_bytes: int | None = None
    network_tx_bytes: int | None = None
    network_errors: int | None = None
    sampled_at: int | None = None


@dataclass(frozen=True, slots=True)
class ResourceFinding:
    metric: str
    value: float | None
    status: ResourceStatus
    message: str


DEFAULT_THRESHOLDS = {
    "cpu_percent": ResourceThreshold(85, 95),
    "memory_percent": ResourceThreshold(85, 95),
    "swap_percent": ResourceThreshold(50, 80),
    "disk_percent": ResourceThreshold(80, 90),
    "inode_percent": ResourceThreshold(80, 90),
    "load_per_cpu": ResourceThreshold(1.5, 3.0),
}


def _validate_sample(sample: ResourceSample) -> None:
    for name in ("cpu_percent", "memory_percent", "swap_percent",
                 "disk_percent", "inode_percent"):
        value = getattr(sample, name)
        if value is not None and (
            not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 100
        ):
            raise ValueError(f"{name} must be a finite percentage from 0 to 100.")
    if sample.load_per_cpu is not None and (
        not math.isfinite(sample.load_per_cpu) or sample.load_per_cpu < 0
    ):
        raise ValueError("load_per_cpu must be finite and non-negative.")
    for name in ("network_rx_bytes", "network_tx_bytes", "network_errors", "sampled_at"):
        value = getattr(sample, name)
        if value is not None and (not isinstance(value, int) or value < 0):
            raise ValueError(f"{name} must be a non-negative integer.")


def evaluate_resources(
    sample: ResourceSample,
    thresholds: dict[str, ResourceThreshold] | None = None,
) -> tuple[ResourceFinding, ...]:
    """Return independent findings; absent metrics remain UNKNOWN."""
    _validate_sample(sample)
    configured = DEFAULT_THRESHOLDS if thresholds is None else thresholds
    findings: list[ResourceFinding] = []
    for metric, threshold in configured.items():
        if metric not in DEFAULT_THRESHOLDS or not isinstance(threshold, ResourceThreshold):
            raise ValueError(f"Unsupported resource threshold: {metric}")
        value = getattr(sample, metric)
        if value is None:
            findings.append(ResourceFinding(
                metric, None, ResourceStatus.UNKNOWN, "No reading supplied."
            ))
        elif value >= threshold.critical:
            findings.append(ResourceFinding(
                metric, float(value), ResourceStatus.CRITICAL,
                f"{metric} has reached the critical threshold."
            ))
        elif value >= threshold.warning:
            findings.append(ResourceFinding(
                metric, float(value), ResourceStatus.WARNING,
                f"{metric} has reached the warning threshold."
            ))
        else:
            findings.append(ResourceFinding(
                metric, float(value), ResourceStatus.NORMAL,
                f"{metric} is within the configured range."
            ))
    return tuple(findings)
