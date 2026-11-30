"""Tests for bridging authorised game-server status into investigation."""
from datetime import datetime, timezone

import pytest

from orinoco.game_servers.contracts import AdapterCapabilities, ServerReference, ServerStatus
from orinoco.game_servers.investigation import game_server_status_check
from orinoco.game_servers.registry import AdapterSpec
from orinoco.investigation import CheckContext, CheckSpec, InvestigationCoordinator


CHECKED_AT = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
SERVER = ServerReference(customer_id=42, server_id="minecraft-1", game="minecraft_java")


class FakeAdapter:
    spec = AdapterSpec(
        adapter_id="minecraft_java_query",
        display_name="Minecraft Java query",
        games=("minecraft_java",),
        protocols=("server-list-ping",),
        capabilities=AdapterCapabilities(status=True),
    )

    def __init__(self, status=None):
        self.status = status or ServerStatus(
            self.spec.adapter_id,
            SERVER.server_id,
            "online",
            CHECKED_AT,
            players_online=3,
            players_max=20,
            map_name="untrusted map text",
            version="1.21.4",
        )
        self.calls = 0

    async def get_status(self, server):
        self.calls += 1
        return self.status


@pytest.mark.anyio
async def test_healthy_game_status_is_a_quick_check_and_stops_escalation():
    adapter = FakeAdapter()
    quick = game_server_status_check(adapter, SERVER)
    deeper_calls = []

    async def deeper(_):
        deeper_calls.append(True)
        from orinoco.investigation import CheckResult
        return CheckResult("healthy")

    report = await InvestigationCoordinator().investigate(
        CheckContext("42", SERVER.server_id),
        [quick, CheckSpec("targeted_diagnostic", 2, deeper)],
    )

    assert report.final_result.status == "healthy"
    assert report.final_result.details == {"players_online": 3, "players_max": 20}
    assert report.steps[0].result.observed_at == CHECKED_AT
    assert adapter.calls == 1
    assert deeper_calls == []


@pytest.mark.anyio
async def test_tenant_or_resource_mismatch_denies_before_adapter_call():
    adapter = FakeAdapter()
    check = game_server_status_check(adapter, SERVER)

    result = await check.run(CheckContext("43", SERVER.server_id))
    wrong_resource = await check.run(CheckContext("42", "another-server"))

    assert result.status == "permission_denied"
    assert wrong_resource.status == "permission_denied"
    assert adapter.calls == 0


@pytest.mark.anyio
async def test_adapter_without_status_capability_is_not_called():
    adapter = FakeAdapter()
    adapter.spec = AdapterSpec(
        adapter_id="minecraft_java_query",
        display_name="Minecraft Java query",
        games=("minecraft_java",),
        protocols=("server-list-ping",),
        capabilities=AdapterCapabilities(status=False),
    )
    check = game_server_status_check(adapter, SERVER)

    result = await check.run(CheckContext("42", SERVER.server_id))

    assert result.status == "unsupported"
    assert adapter.calls == 0


@pytest.mark.anyio
async def test_adapter_that_does_not_support_server_game_is_not_called():
    adapter = FakeAdapter()
    rust_server = ServerReference(customer_id=42, server_id="minecraft-1", game="rust")
    check = game_server_status_check(adapter, rust_server)

    result = await check.run(CheckContext("42", rust_server.server_id))

    assert result.status == "unsupported"
    assert adapter.calls == 0


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("online", "healthy"),
        ("running", "healthy"),
        ("starting", "degraded"),
        ("restarting", "degraded"),
        ("offline", "unhealthy"),
        ("stopped", "unhealthy"),
        ("timed_out", "timed_out"),
        ("rate_limited", "rate_limited"),
        ("permission_denied", "permission_denied"),
        ("unreachable", "unknown"),
        ("provider-specific-state", "unknown"),
    ],
)
async def test_provider_state_is_mapped_to_a_safe_shared_status(state, expected):
    adapter = FakeAdapter(
        ServerStatus(adapter_id="minecraft_java_query", server_id=SERVER.server_id, state=state, checked_at=CHECKED_AT)
    )
    check = game_server_status_check(adapter, SERVER)

    result = await check.run(CheckContext("42", SERVER.server_id))

    assert result.status == expected


@pytest.mark.anyio
async def test_rate_limited_quick_check_does_not_trigger_deeper_probe():
    adapter = FakeAdapter(
        ServerStatus(
            adapter_id="minecraft_java_query",
            server_id=SERVER.server_id,
            state="rate_limited",
            checked_at=CHECKED_AT,
        )
    )
    deeper_calls = []

    async def deeper(_):
        deeper_calls.append(True)
        from orinoco.investigation import CheckResult
        return CheckResult("healthy")

    report = await InvestigationCoordinator().investigate(
        CheckContext("42", SERVER.server_id),
        [game_server_status_check(adapter, SERVER), CheckSpec("targeted_diagnostic", 2, deeper)],
    )

    assert report.final_result.status == "rate_limited"
    assert len(report.steps) == 1
    assert deeper_calls == []


@pytest.mark.anyio
async def test_mismatched_adapter_or_server_response_is_unknown():
    adapter = FakeAdapter(
        ServerStatus(adapter_id="other-adapter", server_id="other-server", state="online", checked_at=CHECKED_AT)
    )
    check = game_server_status_check(adapter, SERVER)

    result = await check.run(CheckContext("42", SERVER.server_id))

    assert result.status == "unknown"


@pytest.mark.anyio
async def test_game_server_status_cache_is_scoped_and_uses_short_ttl():
    adapter = FakeAdapter()
    coordinator = InvestigationCoordinator()
    check = game_server_status_check(adapter, SERVER, cache_ttl_seconds=5)
    context = CheckContext("42", SERVER.server_id)

    first = await coordinator.investigate(context, [check])
    second = await coordinator.investigate(context, [check])

    assert first.steps[0].cached is False
    assert second.steps[0].cached is True
    assert adapter.calls == 1


def test_game_server_status_check_rejects_invalid_cache_ttl():
    with pytest.raises(ValueError):
        game_server_status_check(FakeAdapter(), SERVER, cache_ttl_seconds=3601)
