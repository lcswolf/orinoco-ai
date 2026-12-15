"""Tests for bounded, redacted Discord support attachment intake."""

import asyncio
from types import SimpleNamespace

import pytest

from orinoco.discord.support_attachments import (
    MAX_ATTACHMENT_BYTES,
    SupportAttachmentError,
    read_support_text_attachments,
    redact_support_secrets,
)


class FakeAttachment:
    def __init__(self, filename: str, data: bytes):
        self.filename = filename
        self.size = len(data)
        self._data = data

    async def read(self):
        return self._data


def test_redacts_common_secrets_before_model_ingestion():
    value = redact_support_secrets(
        "password=hunter2\napi_key: abc123\nAuthorization: Bearer xyz\n"
        '{"password": "json-secret", "api_key": "json-key"}\n'
    )
    assert "hunter2" not in value
    assert "abc123" not in value
    assert "Bearer xyz" not in value
    assert "xyz" not in value
    assert "json-secret" not in value
    assert "json-key" not in value
    assert "[REDACTED]" in value


def test_reads_allowlisted_text_and_normalises_line_endings():
    result = asyncio.run(
        read_support_text_attachments(
            [FakeAttachment("server.properties", b"motd=hello\r\nmax-players=10")]
        )
    )
    assert result == [{
        "filename": "server.properties",
        "text": "motd=hello\nmax-players=10",
    }]


def test_rejects_non_text_files_and_oversized_uploads():
    with pytest.raises(SupportAttachmentError):
        asyncio.run(read_support_text_attachments([FakeAttachment("world.zip", b"zip")]))
    oversized = FakeAttachment("server.log", b"x" * (MAX_ATTACHMENT_BYTES + 1))
    with pytest.raises(SupportAttachmentError):
        asyncio.run(read_support_text_attachments([oversized]))


def test_rejects_invalid_utf8_and_too_many_attachments():
    invalid = FakeAttachment("server.log", b"\xff\xfe")
    with pytest.raises(SupportAttachmentError):
        asyncio.run(read_support_text_attachments([invalid]))
    files = [FakeAttachment(f"{i}.txt", b"ok") for i in range(4)]
    with pytest.raises(SupportAttachmentError):
        asyncio.run(read_support_text_attachments(files))


def test_pending_upload_registration_is_user_scoped_and_expires(monkeypatch):
    from orinoco.discord import support_attachments as intake

    intake._PENDING_UPLOADS.clear()
    now = [100.0]
    monkeypatch.setattr(intake.time, "monotonic", lambda: now[0])
    intake.register_pending_support_upload(
        discord_user_id="123",
        linked_user_id=42,
        server_name="Survival",
        server_identifier="abc123",
        original_request="Why is the server crashing?",
    )
    assert intake._PENDING_UPLOADS["123"]["linked_user_id"] == 42
    assert intake._PENDING_UPLOADS["123"]["server_identifier"] == "abc123"

    message = SimpleNamespace(
        guild=None,
        author=SimpleNamespace(id=123),
        attachments=[FakeAttachment("server.log", b"error")],
        replies=[],
    )

    async def reply(content):
        message.replies.append(content)

    message.reply = reply
    now[0] += intake._PENDING_TTL_SECONDS + 1
    assert asyncio.run(intake.handle_pending_support_upload(message)) is True
    assert "expired" in message.replies[0].lower()
    assert "123" not in intake._PENDING_UPLOADS
