"""Provider-neutral contracts for read-only investigation checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from types import MappingProxyType
from datetime import datetime, timezone
from typing import Awaitable, Callable, Literal, Mapping

CheckStatus = Literal[
    "healthy", "degraded", "unhealthy", "unknown", "unsupported",
    "permission_denied", "timed_out", "rate_limited",
]
CheckDetails = Mapping[str, str | int | float | bool | None]
CheckRunner = Callable[["CheckContext"], Awaitable["CheckResult"]]


def _valid_scope(value: str, label: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError(f"{label} must be a non-empty identifier of at most 128 characters")
    if any(ord(char) < 33 or ord(char) > 126 for char in value):
        raise ValueError(f"{label} must contain printable, non-space ASCII characters")
    return value


@dataclass(frozen=True, slots=True)
class CheckContext:
    """The trusted owner/resource scope supplied by the calling application."""

    tenant_id: str
    resource_id: str

    def __post_init__(self) -> None:
        _valid_scope(self.tenant_id, "tenant_id")
        _valid_scope(self.resource_id, "resource_id")


@dataclass(frozen=True, slots=True)
class CheckResult:
    """A bounded, model-safe result; raw provider payloads and free-form text are excluded."""

    status: CheckStatus
    observed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    details: CheckDetails = field(default_factory=dict)

    def __post_init__(self) -> None:
        allowed = {"healthy", "degraded", "unhealthy", "unknown", "unsupported", "permission_denied", "timed_out", "rate_limited"}
        if not isinstance(self.status, str) or self.status not in allowed:
            raise ValueError("unsupported check status")
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must include a timezone")
        if not isinstance(self.details, Mapping):
            raise ValueError("check details must be a mapping")
        if len(self.details) > 20:
            raise ValueError("check details exceed the 20-field limit")
        safe_details = dict(self.details)
        for key, value in safe_details.items():
            if not isinstance(key, str) or not key.isascii() or not key.replace("_", "").isalnum() or len(key) > 40:
                raise ValueError("check detail keys must be short ASCII identifiers")
            if value is not None and not isinstance(value, (str, int, float, bool)):
                raise ValueError("check detail values must be scalar")
            if isinstance(value, str) and (
                len(value) > 160 or not value.isascii() or not value.isprintable()
            ):
                raise ValueError("check detail strings must be printable ASCII and at most 160 characters")
            if isinstance(value, float) and not isfinite(value):
                raise ValueError("check detail numbers must be finite")
            if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) > 10**15:
                raise ValueError("check detail numbers exceed the permitted range")
        object.__setattr__(self, "details", MappingProxyType(safe_details))


@dataclass(frozen=True, slots=True)
class CheckSpec:
    """One explicitly registered read-only check and its escalation policy."""

    name: str
    level: int
    run: CheckRunner
    escalate_on: frozenset[CheckStatus] = frozenset({"degraded", "unhealthy", "unknown", "unsupported", "timed_out"})
    cache_ttl_seconds: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.isascii() or not self.name.replace("_", "").isalnum() or not 1 <= len(self.name) <= 64:
            raise ValueError("check name must be a short ASCII identifier")
        if not isinstance(self.level, int) or isinstance(self.level, bool) or not 1 <= self.level <= 3:
            raise ValueError("check level must be between 1 and 3")
        if not callable(self.run):
            raise ValueError("check runner must be callable")
        allowed_statuses = {
            "healthy", "degraded", "unhealthy", "unknown", "unsupported",
            "permission_denied", "timed_out", "rate_limited",
        }
        if not isinstance(self.escalate_on, (set, frozenset)) or not self.escalate_on <= allowed_statuses:
            raise ValueError("escalate_on contains an unsupported status")
        if (
            isinstance(self.cache_ttl_seconds, bool)
            or not isinstance(self.cache_ttl_seconds, (int, float))
            or not isfinite(self.cache_ttl_seconds)
            or not 0 <= self.cache_ttl_seconds <= 3600
        ):
            raise ValueError("cache TTL must be between 0 and 3600 seconds")
        object.__setattr__(self, "escalate_on", frozenset(self.escalate_on))
