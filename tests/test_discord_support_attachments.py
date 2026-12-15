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
    )
    assert "hunter2" not in value
    assert "abc123" not in value
    assert "Bearer xyz" not in value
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
