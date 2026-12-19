"""Failure-injection tests for the exact-server support setup lookup."""

import asyncio

import pytest

from orinoco.discord.support_setup import lookup_support_setup


def test_setup_lookup_uses_exact_verified_server_context():
    calls = []

    async def fetch(origin, token, server_id):
        calls.append((origin, token, server_id))
        return {"name": "Minecraft Java", "uuid": "setup-uuid"}

    result = asyncio.run(lookup_support_setup(
        panel_origin="https://panel.example.test",
        client_token="test-token",
        server_identifier="server-exact",
        fetch_setup=fetch,
    ))

    assert result == {"name": "Minecraft Java", "uuid": "setup-uuid"}
    assert calls == [("https://panel.example.test", "test-token", "server-exact")]


def test_setup_lookup_propagates_provider_failure_for_stage_aware_handling():
    async def fetch(origin, token, server_id):
        raise TimeoutError("private provider response")

    with pytest.raises(TimeoutError):
        asyncio.run(lookup_support_setup(
            panel_origin="https://panel.example.test",
            client_token="test-token",
            server_identifier="server-exact",
            fetch_setup=fetch,
        ))


@pytest.mark.parametrize("field,value", [
    ("panel_origin", ""),
    ("client_token", ""),
    ("server_identifier", ""),
])
def test_setup_lookup_rejects_incomplete_authorised_context(field, value):
    values = {
        "panel_origin": "https://panel.example.test",
        "client_token": "test-token",
        "server_identifier": "server-exact",
        "fetch_setup": None,
    }
    values[field] = value

    async def unused(*args):
        raise AssertionError("provider must not be called")

    values["fetch_setup"] = unused
    with pytest.raises(ValueError):
        asyncio.run(lookup_support_setup(**values))
