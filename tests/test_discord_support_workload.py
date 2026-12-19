"""Failure-injection tests for Ask Orinoco workload assessment."""

import asyncio

import pytest

from orinoco.discord.support_workload import assess_support_workload


def test_workload_assessment_uses_exact_customer_server_and_setup():
    calls = []

    class Service:
        async def assess_workload(self, **kwargs):
            calls.append(kwargs)
            return {"status": "identified", "workload": "minecraft_java"}

    def factory(**kwargs):
        calls.append(kwargs)
        return Service()

    setup = {"uuid": "setup-123", "name": "Minecraft Java"}
    result = asyncio.run(assess_support_workload(
        service_factory=factory,
        authenticated_user_id=42,
        server_id="server-abc",
        server_setup=setup,
        game="minecraft",
        database_path="test.sqlite3",
    ))
    assert result == {"status": "identified", "workload": "minecraft_java"}
    assert calls == [
        {"database_path": "test.sqlite3"},
        {
            "authenticated_user_id": 42,
            "server_id": "server-abc",
            "egg": setup,
            "game": "minecraft",
        },
    ]


def test_workload_factory_failure_propagates_without_retry():
    calls = 0

    def factory(**kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("private service failure")

    with pytest.raises(RuntimeError):
        asyncio.run(assess_support_workload(
            service_factory=factory,
            authenticated_user_id=42,
            server_id="server-abc",
            server_setup={"uuid": "setup-123"},
            game="minecraft",
            database_path="test.sqlite3",
        ))
    assert calls == 1


def test_workload_assessment_failure_propagates_without_retry():
    calls = 0

    class Service:
        async def assess_workload(self, **kwargs):
            nonlocal calls
            calls += 1
            raise TimeoutError("private protocol failure")

    with pytest.raises(TimeoutError):
        asyncio.run(assess_support_workload(
            service_factory=lambda **kwargs: Service(),
            authenticated_user_id=42,
            server_id="server-abc",
            server_setup={"uuid": "setup-123"},
            game="minecraft",
            database_path="test.sqlite3",
        ))
    assert calls == 1
