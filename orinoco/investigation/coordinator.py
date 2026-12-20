"""Small async coordinator for quick-first, read-only investigation."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from datetime import timezone
from time import monotonic
from typing import Callable, Sequence

from orinoco.investigation.contracts import CheckContext, CheckResult, CheckSpec


_SAFE_REPORT_DETAIL_KEYS = frozenset({
    "players_online", "players_max", "online", "latency_ms",
    "cpu_percent", "memory_bytes", "disk_bytes",
})


@dataclass(frozen=True, slots=True)
class InvestigationStep:
    check: str
    level: int
    result: CheckResult
    cached: bool


@dataclass(frozen=True, slots=True)
class InvestigationReport:
    steps: tuple[InvestigationStep, ...]

    @property
    def final_result(self) -> CheckResult:
        return self.steps[-1].result

    def as_dict(self) -> dict[str, object]:
        """Return a bounded, provider-neutral report suitable for API/UI handoff.

        CheckResult already validates scalar detail fields and timestamps. This
        serializer deliberately excludes tenant/resource identifiers, provider
        payloads, exception text and generated recommendations.
        """
        return {
            "schema_version": 1,
            "status": self.final_result.status,
            "steps": [
                {
                    "check": step.check,
                    "level": step.level,
                    "status": step.result.status,
                    "observed_at": step.result.observed_at.astimezone(timezone.utc).isoformat(),
                    "cached": step.cached,
                    "details": {
                        key: value
                        for key, value in step.result.details.items()
                        if key in _SAFE_REPORT_DETAIL_KEYS
                        and isinstance(value, (int, float, bool))
                    },
                }
                for step in self.steps
            ],
        }


class InvestigationBusy(RuntimeError):
    """Raised when the bounded investigation admission queue is full."""


class InvestigationCoordinator:
    """Run explicitly supplied checks in order, escalating only when justified.

    The coordinator performs no network or filesystem I/O. Callers must supply
    trusted owner-scoped identifiers and pre-authorised check specifications.
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = 3.0,
        max_concurrent_checks: int = 4,
        max_queued_investigations: int = 32,
        max_cache_entries: int = 512,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if not 0.05 <= timeout_seconds <= 30:
            raise ValueError("timeout_seconds must be between 0.05 and 30")
        if not 1 <= max_concurrent_checks <= 64:
            raise ValueError("max_concurrent_checks must be between 1 and 64")
        if not 0 <= max_queued_investigations <= 1024:
            raise ValueError("max_queued_investigations must be between 0 and 1024")
        if not 0 <= max_cache_entries <= 10000:
            raise ValueError("max_cache_entries must be between 0 and 10000")
        self._timeout = timeout_seconds
        self._semaphore = asyncio.Semaphore(max_concurrent_checks)
        self._max_in_flight = max_concurrent_checks + max_queued_investigations
        self._admission_lock = asyncio.Lock()
        self._in_flight = 0
        self._max_cache_entries = max_cache_entries
        self._clock = clock
        self._cache: OrderedDict[tuple[str, str, str], tuple[float, CheckResult]] = OrderedDict()

    def clear_cache(self) -> None:
        """Invalidate all cached observations, for example after a config change."""
        self._cache.clear()

    def _cached(self, key: tuple[str, str, str], ttl: float) -> CheckResult | None:
        if ttl <= 0 or key not in self._cache:
            return None
        expires, result = self._cache[key]
        if self._clock() >= expires:
            del self._cache[key]
            return None
        self._cache.move_to_end(key)
        return result

    def _store(self, key: tuple[str, str, str], result: CheckResult, ttl: float) -> None:
        if ttl <= 0 or self._max_cache_entries == 0 or result.status in {"permission_denied", "timed_out", "unknown"}:
            return
        self._cache[key] = (self._clock() + ttl, result)
        self._cache.move_to_end(key)
        while len(self._cache) > self._max_cache_entries:
            self._cache.popitem(last=False)

    async def _run_one(self, spec: CheckSpec, context: CheckContext) -> tuple[CheckResult, bool]:
        key = (context.tenant_id, context.resource_id, spec.name)
        cached = self._cached(key, spec.cache_ttl_seconds)
        if cached is not None:
            return cached, True
        try:
            async with self._semaphore:
                result = await asyncio.wait_for(spec.run(context), timeout=self._timeout)
            if not isinstance(result, CheckResult):
                result = CheckResult(status="unknown")
        except asyncio.TimeoutError:
            result = CheckResult(status="timed_out")
        except asyncio.CancelledError:
            raise
        except Exception:
            # Provider exception text can contain secrets or untrusted payloads.
            result = CheckResult(status="unknown")
        self._store(key, result, spec.cache_ttl_seconds)
        return result, False

    async def investigate(
        self,
        context: CheckContext,
        checks: Sequence[CheckSpec],
        *,
        max_level: int = 3,
        requested_check: str | None = None,
    ) -> InvestigationReport:
        """Run a quick check, then selectively escalate within the caller's ceiling.

        Set max_level=1 for quick-only operation or provide a lower ceiling when
        deeper diagnostics have not been authorised. A requested_check may select
        one exact registered check directly when the user explicitly asks for it;
        the caller remains responsible for authorising that CheckSpec.
        """
        if not checks:
            raise ValueError("at least one check is required")
        if not isinstance(max_level, int) or isinstance(max_level, bool) or not 1 <= max_level <= 3:
            raise ValueError("max_level must be between 1 and 3")
        names = [item.name for item in checks]
        if len(names) != len(set(names)):
            raise ValueError("check names must be unique within an investigation")
        ordered = sorted(checks, key=lambda item: (item.level, item.name))
        if requested_check is not None:
            selected = next((item for item in ordered if item.name == requested_check), None)
            if selected is None:
                raise ValueError("requested check is not registered for this investigation")
            if selected.level > max_level:
                raise PermissionError("requested check exceeds the authorised investigation level")
            selected_checks = [selected]
        else:
            if ordered[0].level != 1:
                raise ValueError("the first investigation check must be level 1")
            selected_checks = ordered

        async with self._admission_lock:
            if self._in_flight >= self._max_in_flight:
                raise InvestigationBusy("The investigation queue is full; please try again shortly.")
            self._in_flight += 1
        try:
            steps: list[InvestigationStep] = []
            previous: CheckResult | None = None
            previous_spec: CheckSpec | None = None
            for spec in selected_checks:
                if spec.level > max_level:
                    break
                if previous is not None and previous_spec is not None and previous.status not in previous_spec.escalate_on:
                    break
                result, cached = await self._run_one(spec, context)
                steps.append(InvestigationStep(spec.name, spec.level, result, cached))
                previous = result
                previous_spec = spec
                if requested_check is not None or result.status not in spec.escalate_on:
                    break
            return InvestigationReport(tuple(steps))
        finally:
            async with self._admission_lock:
                self._in_flight -= 1
