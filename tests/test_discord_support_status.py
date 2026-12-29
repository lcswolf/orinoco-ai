"""Failure-injection tests for Ask Orinoco's read-only status refresh."""

import asyncio

from orinoco.discord.support_status import refresh_support_status


def test_status_refresh_uses_exact_authorised_server_and_formats_fresh_result():
    calls = []

    async def refresh(origin, token, server_id):
        calls.append((origin, token, server_id))
        return {"current_state": "running"}

    result = asyncio.run(refresh_support_status(
        panel_origin="https://panel.example.test",
        client_token="test-token",
        server_identifier="server-exact",
        stale_snapshot="old menu snapshot",
        refresh_resources=refresh,
        format_summary=lambda status: f"state={status['current_state']}",
    ))

    assert result.status == {"current_state": "running"}
    assert result.summary == "state=running"
    assert result.error_type is None
    assert calls == [("https://panel.example.test", "test-token", "server-exact")]


def test_status_refresh_failure_marks_menu_snapshot_stale_without_fabricating_status():
    async def refresh(origin, token, server_id):
        raise TimeoutError("provider response contains private details")

    result = asyncio.run(refresh_support_status(
        panel_origin="https://panel.example.test",
        client_token="test-token",
        server_identifier="server-exact",
        stale_snapshot="last known running",
        refresh_resources=refresh,
        format_summary=lambda status: "must not be called",
    ))

    assert result.status is None
    assert result.error_type == "TimeoutError"
    assert "last known running" in result.summary
    assert "potentially stale" in result.summary
    assert "provider response contains private details" not in result.summary
    assert "must not be called" not in result.summary
