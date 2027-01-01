from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from orinoco.hosting import console_transport
from orinoco.hosting.pterodactyl import PterodactylAuthenticationError, PterodactylError


class _Message:
    def __init__(self, payload):
        self.type = aiohttp.WSMsgType.TEXT
        self.data = json.dumps(payload, ensure_ascii=False)


class _Socket:
    def __init__(self, messages):
        self.messages = list(messages)
        self.sent = []
        self.closed = False

    async def send_json(self, payload):
        self.sent.append(payload)

    async def receive(self):
        if self.messages:
            return self.messages.pop(0)
        await asyncio.sleep(0.02)
        raise asyncio.TimeoutError

    async def close(self):
        self.closed = True


class _SocketContext:
    def __init__(self, socket):
        self.socket = socket

    async def __aenter__(self):
        return self.socket

    async def __aexit__(self, *_args):
        await self.socket.close()


class _Session:
    def __init__(self, socket, **kwargs):
        assert kwargs["trust_env"] is False
        self.socket = socket

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def ws_connect(self, url, **kwargs):
        assert url == "wss://node.example.test/api/servers/uuid/ws"
        assert kwargs["max_msg_size"] == console_transport.MAX_MESSAGE_BYTES
        return _SocketContext(self.socket)


def _patch_credentials(monkeypatch):
    async def credentials(_origin, _token, _identifier):
        return {
            "socket": "wss://node.example.test/api/servers/uuid/ws",
            "token": "short-lived-secret-token",
        }

    monkeypatch.setattr(console_transport, "get_server_websocket_credentials", credentials)


def test_capture_sends_only_auth_and_send_logs_and_returns_redacted_excerpt(monkeypatch):
    _patch_credentials(monkeypatch)
    socket = _Socket([
        _Message({"event": "auth success"}),
        _Message({"event": "console output", "args": ["Server ready password=hunter2"]}),
    ])
    monkeypatch.setattr(
        console_transport.aiohttp,
        "ClientSession",
        lambda **kwargs: _Session(socket, **kwargs),
    )

    result = asyncio.run(console_transport.capture_console_snapshot(
        "https://panel.example.test", "ptlc_customer", "owned123"
    ))

    assert [item["event"] for item in socket.sent] == ["auth", "send logs"]
    assert socket.sent[0]["args"] == ["short-lived-secret-token"]
    assert all(item["event"] not in {"send command", "set state"} for item in socket.sent)
    assert result.line_count == 1
    assert result.provider_status == "captured"
    assert "hunter2" not in result.lines[0]
    assert socket.closed is True


def test_missing_permission_fails_before_opening_socket(monkeypatch):
    async def denied(*_args):
        raise PterodactylAuthenticationError("websocket permission denied")

    def no_session(**_kwargs):
        raise AssertionError("socket must not open without permission")

    monkeypatch.setattr(console_transport, "get_server_websocket_credentials", denied)
    monkeypatch.setattr(console_transport.aiohttp, "ClientSession", no_session)
    with pytest.raises(PterodactylAuthenticationError):
        asyncio.run(console_transport.capture_console_snapshot(
            "https://panel.example.test", "ptlc_customer", "other123"
        ))


def test_expired_token_fails_closed_and_closes_socket(monkeypatch):
    _patch_credentials(monkeypatch)
    socket = _Socket([
        _Message({"event": "auth success"}),
        _Message({"event": "token expired"}),
    ])
    monkeypatch.setattr(
        console_transport.aiohttp,
        "ClientSession",
        lambda **kwargs: _Session(socket, **kwargs),
    )
    with pytest.raises(PterodactylAuthenticationError):
        asyncio.run(console_transport.capture_console_snapshot(
            "https://panel.example.test", "ptlc_customer", "owned123"
        ))
    assert socket.closed is True
    assert [item["event"] for item in socket.sent] == ["auth", "send logs"]


def test_unknown_or_control_event_is_rejected_without_outbound_control(monkeypatch):
    _patch_credentials(monkeypatch)
    socket = _Socket([
        _Message({"event": "auth success"}),
        _Message({"event": "send command", "args": ["unsafe"]}),
    ])
    monkeypatch.setattr(
        console_transport.aiohttp,
        "ClientSession",
        lambda **kwargs: _Session(socket, **kwargs),
    )
    with pytest.raises(PterodactylError, match="unsupported console event"):
        asyncio.run(console_transport.capture_console_snapshot(
            "https://panel.example.test", "ptlc_customer", "owned123"
        ))
    assert [item["event"] for item in socket.sent] == ["auth", "send logs"]
    assert socket.closed is True


def test_capture_rejects_invalid_duration(monkeypatch):
    _patch_credentials(monkeypatch)
    with pytest.raises(ValueError, match="duration"):
        asyncio.run(console_transport.capture_console_snapshot(
            "https://panel.example.test", "ptlc_customer", "owned123",
            capture_seconds=30,
        ))


class _RawMessage:
    type = aiohttp.WSMsgType.TEXT

    def __init__(self, data):
        self.data = data


def test_malformed_json_fails_closed_and_closes_socket(monkeypatch):
    _patch_credentials(monkeypatch)
    socket = _Socket([
        _Message({"event": "auth success"}),
        _RawMessage("{not-json"),
    ])
    monkeypatch.setattr(
        console_transport.aiohttp,
        "ClientSession",
        lambda **kwargs: _Session(socket, **kwargs),
    )
    with pytest.raises(PterodactylError, match="malformed console data"):
        asyncio.run(console_transport.capture_console_snapshot(
            "https://panel.example.test", "ptlc_customer", "owned123"
        ))
    assert socket.closed is True


def test_oversized_websocket_message_is_rejected(monkeypatch):
    _patch_credentials(monkeypatch)
    socket = _Socket([
        _Message({"event": "auth success"}),
        _RawMessage("x" * (console_transport.MAX_MESSAGE_BYTES + 1)),
    ])
    monkeypatch.setattr(
        console_transport.aiohttp,
        "ClientSession",
        lambda **kwargs: _Session(socket, **kwargs),
    )
    with pytest.raises(PterodactylError, match="exceeded the safety limit"):
        asyncio.run(console_transport.capture_console_snapshot(
            "https://panel.example.test", "ptlc_customer", "owned123"
        ))
    assert socket.closed is True


def test_multibyte_console_output_obeys_total_byte_budget(monkeypatch):
    _patch_credentials(monkeypatch)
    socket = _Socket([
        _Message({"event": "auth success"}),
        *[
            _Message({"event": "console output", "args": ["🙂" * 1000]})
            for _ in range(7)
        ],
    ])
    monkeypatch.setattr(
        console_transport.aiohttp,
        "ClientSession",
        lambda **kwargs: _Session(socket, **kwargs),
    )
    result = asyncio.run(console_transport.capture_console_snapshot(
        "https://panel.example.test", "ptlc_customer", "owned123"
    ))
    assert result.truncated is True
    assert result.byte_count <= console_transport.MAX_CONSOLE_BYTES
    assert result.line_count <= console_transport.MAX_CONSOLE_LINES
    assert socket.closed is True
