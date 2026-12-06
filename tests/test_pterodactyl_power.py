"""Tests for the narrowly scoped Pterodactyl server power adapter."""

import asyncio
from contextlib import asynccontextmanager

import pytest

from orinoco.hosting import pterodactyl
from orinoco.runtime_settings import reset_runtime_settings


def test_server_permissions_are_allowlisted_from_customer_server_details(monkeypatch):
    async def request(_origin, _token, endpoint):
        assert endpoint == "/api/client/servers/abc123"
        return {
            "attributes": {
                "permissions": ["control.start", "control.stop", "control.restart", "file.read"]
            }
        }

    monkeypatch.setattr(pterodactyl, "_request_json", request)
    result = asyncio.run(
        pterodactyl.get_server_permissions(
            "https://panel.example.test", "ptlc_customer", "abc123"
        )
    )
    assert result == frozenset(
        {"control.start", "control.stop", "control.restart", "file.read"}
    )


@pytest.mark.parametrize("identifier", ["../admin", "", "a/b", "x" * 65])
def test_server_permissions_reject_untrusted_identifiers(monkeypatch, identifier):
    async def unexpected(*_args):
        raise AssertionError("The Panel must not be contacted for invalid identifiers.")

    monkeypatch.setattr(pterodactyl, "_request_json", unexpected)
    with pytest.raises(pterodactyl.PterodactylError):
        asyncio.run(
            pterodactyl.get_server_permissions(
                "https://panel.example.test", "ptlc_customer", identifier
            )
        )


def test_server_power_signal_uses_fixed_endpoint_and_exact_payload(monkeypatch):
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    reset_runtime_settings()
    calls = []

    class FakeResponse:
        status_code = 204
        headers = {}
        content = b""

        @property
        def is_redirect(self):
            return False

        async def aiter_bytes(self):
            yield b""

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        @asynccontextmanager
        async def stream(self, method, url, *, headers, json):
            calls.append((method, url, headers, json))
            yield FakeResponse()

    monkeypatch.setattr(pterodactyl.httpx, "AsyncClient", lambda **_kwargs: FakeClient())
    try:
        asyncio.run(
            pterodactyl.send_server_power_signal(
                "https://panel.example.test", "ptlc_customer", "abc123", "restart"
            )
        )
    finally:
        reset_runtime_settings()

    assert len(calls) == 1
    method, url, headers, payload = calls[0]
    assert method == "POST"
    assert url == "https://panel.example.test/api/client/servers/abc123/power"
    assert headers["Authorization"] == "Bearer ptlc_customer"
    assert payload == {"signal": "restart"}


@pytest.mark.parametrize("signal", ["console", "kill", "delete", "../restart", "", None, []])
def test_server_power_signal_rejects_unsupported_operations_before_network(signal, monkeypatch):
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    reset_runtime_settings()

    def unexpected(**_kwargs):
        raise AssertionError("The Panel must not be contacted for an unsupported signal.")

    monkeypatch.setattr(pterodactyl.httpx, "AsyncClient", unexpected)
    try:
        with pytest.raises(pterodactyl.PterodactylError):
            asyncio.run(
                pterodactyl.send_server_power_signal(
                    "https://panel.example.test", "ptlc_customer", "abc123", signal
                )
            )
    finally:
        reset_runtime_settings()


def test_server_power_signal_rejects_a_different_panel_origin(monkeypatch):
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    reset_runtime_settings()

    def unexpected(**_kwargs):
        raise AssertionError("The configured Panel origin must be enforced.")

    monkeypatch.setattr(pterodactyl.httpx, "AsyncClient", unexpected)
    try:
        with pytest.raises(pterodactyl.PterodactylError, match="does not match"):
            asyncio.run(
                pterodactyl.send_server_power_signal(
                    "https://attacker.example", "ptlc_customer", "abc123", "start"
                )
            )
    finally:
        reset_runtime_settings()


def test_server_power_signal_denies_permission_errors_without_retry(monkeypatch):
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    reset_runtime_settings()
    calls = []

    class FakeResponse:
        status_code = 403
        headers = {}
        content = b""

        @property
        def is_redirect(self):
            return False

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        @asynccontextmanager
        async def stream(self, *_args, **_kwargs):
            calls.append("post")
            yield FakeResponse()

    monkeypatch.setattr(pterodactyl.httpx, "AsyncClient", lambda **_kwargs: FakeClient())
    try:
        with pytest.raises(pterodactyl.PterodactylError, match="lacks permission"):
            asyncio.run(
                pterodactyl.send_server_power_signal(
                    "https://panel.example.test", "ptlc_customer", "abc123", "stop"
                )
            )
    finally:
        reset_runtime_settings()

    assert calls == ["post"]


def test_server_power_signal_marks_server_errors_as_uncertain_and_does_not_retry(monkeypatch):
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    reset_runtime_settings()
    calls = []

    class FakeResponse:
        status_code = 500
        headers = {}

        @property
        def is_redirect(self):
            return False

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        @asynccontextmanager
        async def stream(self, *_args, **_kwargs):
            calls.append("post")
            yield FakeResponse()

    monkeypatch.setattr(pterodactyl.httpx, "AsyncClient", lambda **_kwargs: FakeClient())
    try:
        with pytest.raises(pterodactyl.PterodactylOutcomeUnknownError, match="Check the server"):
            asyncio.run(
                pterodactyl.send_server_power_signal(
                    "https://panel.example.test", "ptlc_customer", "abc123", "restart"
                )
            )
    finally:
        reset_runtime_settings()

    assert calls == ["post"]
