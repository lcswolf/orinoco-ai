from __future__ import annotations

import asyncio

import pytest

from orinoco.investigation import CheckContext, CheckResult, CheckSpec, InvestigationCoordinator


@pytest.fixture
def context():
    return CheckContext(tenant_id="customer-1", resource_id="server-1")


@pytest.mark.anyio
async def test_healthy_quick_check_stops_without_running_deeper_checks(context):
    calls = []

    async def quick(_):
        calls.append("quick")
        return CheckResult("healthy", details={"players": 2, "capacity": 20})

    async def deep(_):
        calls.append("deep")
        return CheckResult("healthy")

    report = await InvestigationCoordinator().investigate(
        context,
        [CheckSpec("quick", 1, quick), CheckSpec("deep", 2, deep)],
    )

    assert calls == ["quick"]
    assert len(report.steps) == 1
    assert report.final_result.status == "healthy"


@pytest.mark.anyio
async def test_degraded_quick_check_escalates_to_targeted_diagnosis(context):
    calls = []

    async def quick(_):
        calls.append("quick")
        return CheckResult("degraded")

    async def targeted(_):
        calls.append("targeted")
        return CheckResult("healthy")

    report = await InvestigationCoordinator().investigate(
        context,
        [CheckSpec("quick", 1, quick), CheckSpec("targeted", 2, targeted)],
    )

    assert calls == ["quick", "targeted"]
    assert [step.level for step in report.steps] == [1, 2]
    assert report.final_result.status == "healthy"


@pytest.mark.anyio
async def test_quick_only_ceiling_prevents_escalation(context):
    calls = []

    async def check(_):
        calls.append("ran")
        return CheckResult("unhealthy")

    report = await InvestigationCoordinator().investigate(
        context,
        [CheckSpec("quick", 1, check), CheckSpec("deep", 2, check)],
        max_level=1,
    )

    assert calls == ["ran"]
    assert len(report.steps) == 1


@pytest.mark.anyio
async def test_timeout_is_reported_as_timed_out_not_offline(context):
    async def slow(_):
        await asyncio.sleep(0.1)
        return CheckResult("healthy")

    report = await InvestigationCoordinator(timeout_seconds=0.05).investigate(
        context, [CheckSpec("quick", 1, slow)]
    )

    assert report.final_result.status == "timed_out"


@pytest.mark.anyio
async def test_provider_exception_is_sanitised_and_does_not_leak_text(context):
    async def broken(_):
        raise RuntimeError("token=secret-value")

    report = await InvestigationCoordinator().investigate(context, [CheckSpec("quick", 1, broken)])

    assert report.final_result.status == "unknown"
    assert "secret-value" not in repr(report)


@pytest.mark.anyio
async def test_cache_is_scoped_to_tenant_and_resource(context):
    calls = []

    async def quick(ctx):
        calls.append((ctx.tenant_id, ctx.resource_id))
        return CheckResult("healthy", details={"online": True})

    coordinator = InvestigationCoordinator()
    spec = CheckSpec("quick", 1, quick, cache_ttl_seconds=30)
    first = await coordinator.investigate(context, [spec])
    second = await coordinator.investigate(context, [spec])
    other_customer = await coordinator.investigate(
        CheckContext("customer-2", "server-1"), [spec]
    )
    other_resource = await coordinator.investigate(
        CheckContext("customer-1", "server-2"), [spec]
    )

    assert [step.cached for step in first.steps] == [False]
    assert [step.cached for step in second.steps] == [True]
    assert [step.cached for step in other_customer.steps] == [False]
    assert [step.cached for step in other_resource.steps] == [False]
    assert len(calls) == 3


@pytest.mark.anyio
async def test_expired_cache_entry_is_refreshed(context):
    now = [10.0]
    calls = []

    async def quick(_):
        calls.append(1)
        return CheckResult("healthy")

    coordinator = InvestigationCoordinator(clock=lambda: now[0])
    spec = CheckSpec("quick", 1, quick, cache_ttl_seconds=5)
    await coordinator.investigate(context, [spec])
    now[0] = 16.0
    report = await coordinator.investigate(context, [spec])

    assert len(calls) == 2
    assert report.steps[0].cached is False


def test_check_context_rejects_untrusted_or_invalid_scope():
    with pytest.raises(ValueError):
        CheckContext("customer\nother", "server-1")
    with pytest.raises(ValueError):
        CheckContext("customer-1", " ")


def test_result_rejects_unbounded_or_non_scalar_details():
    with pytest.raises(ValueError):
        CheckResult("healthy", details={"raw": {"provider": "payload"}})
    with pytest.raises(ValueError):
        CheckResult("healthy", details={"message": "x" * 161})


def test_spec_rejects_invalid_levels_and_cache_ttls():
    async def quick(_):
        return CheckResult("healthy")

    with pytest.raises(ValueError):
        CheckSpec("quick", 0, quick)
    with pytest.raises(ValueError):
        CheckSpec("quick", 1, quick, cache_ttl_seconds=3601)


@pytest.mark.anyio
async def test_explicit_request_runs_only_the_named_authorised_check(context):
    calls = []

    async def quick(_):
        calls.append("quick")
        return CheckResult("healthy")

    async def requested(_):
        calls.append("requested")
        return CheckResult("healthy", details={"diagnostic": "complete"})

    report = await InvestigationCoordinator().investigate(
        context,
        [CheckSpec("quick", 1, quick), CheckSpec("requested", 3, requested)],
        requested_check="requested",
        max_level=3,
    )

    assert calls == ["requested"]
    assert [step.check for step in report.steps] == ["requested"]


@pytest.mark.anyio
async def test_explicit_request_cannot_exceed_authorised_level(context):
    async def check(_):
        return CheckResult("healthy")

    with pytest.raises(PermissionError):
        await InvestigationCoordinator().investigate(
            context,
            [CheckSpec("advanced", 3, check)],
            requested_check="advanced",
            max_level=2,
        )


@pytest.mark.anyio
async def test_full_admission_queue_rejects_new_work_and_releases_slot(context):
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow(_):
        started.set()
        await release.wait()
        return CheckResult("healthy")

    coordinator = InvestigationCoordinator(
        max_concurrent_checks=1,
        max_queued_investigations=0,
    )
    checks = [CheckSpec("quick", 1, slow)]
    first = asyncio.create_task(coordinator.investigate(context, checks))
    await started.wait()

    from orinoco.investigation.coordinator import InvestigationBusy

    with pytest.raises(InvestigationBusy):
        await coordinator.investigate(context, checks)

    release.set()
    await first
    again = await coordinator.investigate(context, checks)
    assert again.final_result.status == "healthy"


def test_result_details_are_immutable_and_reject_non_finite_numbers():
    from math import nan

    result = CheckResult("healthy", details={"online": True})
    with pytest.raises(TypeError):
        result.details["online"] = False
    with pytest.raises(ValueError):
        CheckResult("healthy", details={"latency": nan})



@pytest.mark.anyio
async def test_investigation_report_serializes_bounded_evidence_without_scope_or_provider_text(context):
    from datetime import datetime, timezone

    async def quick(_):
        return CheckResult(
            "degraded",
            observed_at=datetime(2026, 12, 20, 1, 0, tzinfo=timezone.utc),
            details={
                "players_online": 3,
                "players_max": 20,
                "provider_message": "customer-1 server-1 secret details",
                "debug_note": "must not be exported",
            },
        )

    report = await InvestigationCoordinator().investigate(
        context, [CheckSpec("quick", 1, quick)]
    )
    exported = report.as_dict()

    assert exported == {
        "schema_version": 1,
        "status": "degraded",
        "steps": [{
            "check": "quick",
            "level": 1,
            "status": "degraded",
            "observed_at": "2026-12-20T01:00:00+00:00",
            "cached": False,
            "details": {"players_online": 3, "players_max": 20},
        }],
    }
    assert "customer-1" not in repr(exported)
    assert "server-1" not in repr(exported)
