"""Failure-injection tests for Ask Orinoco reference construction."""

import asyncio

import pytest

from orinoco.discord.support_references import (
    build_hosting_support_reference,
    build_knowledge_support_reference,
)


def test_hosting_reference_builder_receives_exact_customer_context():
    calls = []

    async def builder(**kwargs):
        calls.append(kwargs)
        return "approved hosting context"

    result = asyncio.run(build_hosting_support_reference(
        builder=builder,
        user_id=42,
        message="Help with my selected service",
        database_path="test.sqlite3",
    ))
    assert result == "approved hosting context"
    assert calls == [{
        "user_id": 42,
        "message": "Help with my selected service",
        "database_path": "test.sqlite3",
    }]


def test_hosting_reference_failure_is_propagated_without_fallback():
    calls = 0

    async def builder(**kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("private hosting provider detail")

    with pytest.raises(RuntimeError):
        asyncio.run(build_hosting_support_reference(
            builder=builder,
            user_id=42,
            message="Help",
            database_path="test.sqlite3",
        ))
    assert calls == 1


def test_knowledge_reference_is_bound_to_exact_selected_setup():
    calls = []
    setup = {"uuid": "setup-123", "name": "Minecraft Java"}

    def builder(message, *, server_egg, database_path):
        calls.append((message, server_egg, database_path))
        return "approved knowledge excerpt"

    result = build_knowledge_support_reference(
        builder=builder,
        message="How do I configure this server?",
        server_setup=setup,
        database_path="test.sqlite3",
    )
    assert result == "approved knowledge excerpt"
    assert calls == [("How do I configure this server?", setup, "test.sqlite3")]


def test_knowledge_reference_failure_is_not_silently_replaced():
    def builder(*args, **kwargs):
        raise RuntimeError("private knowledge storage detail")

    with pytest.raises(RuntimeError):
        build_knowledge_support_reference(
            builder=builder,
            message="Help",
            server_setup=None,
            database_path="test.sqlite3",
        )
