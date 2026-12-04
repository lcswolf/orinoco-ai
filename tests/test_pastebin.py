from __future__ import annotations

import io
import zipfile

import anyio
import pytest

from orinoco import pastebin
from orinoco.db import initialise_database


@pytest.fixture(autouse=True)
def _isolated_operator_credentials_database(tmp_path, monkeypatch):
    database = tmp_path / "pastebin-credentials.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)


def _support_zip() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("diagnostics.json", '{\n  "status": "warning",\n  "version": "test"\n}')
        archive.writestr(
            "logs/recent-console.log",
            "Orinoco application console log (redacted)\n[2026-12-02T00:00:00Z] ERROR orinoco.llm (llm.request_failed)\n",
        )
        archive.writestr("manifest.json", '{"privacy":"safe"}')
    return output.getvalue()


def test_preview_preserves_report_sections_and_console_format(monkeypatch):
    async def fake_bundle(*, snapshot_lines=500):
        assert snapshot_lines == 500
        return _support_zip()

    monkeypatch.setattr(pastebin, "build_support_bundle", fake_bundle)
    report = anyio.run(pastebin.build_pastebin_preview)

    assert report.startswith("ORINOCO AI — REDACTED SUPPORT REPORT")
    assert "DIAGNOSTICS (JSON)" in report
    assert "```json" in report
    assert "RECENT APPLICATION CONSOLE (REDACTED)" in report
    assert "```text" in report
    assert "llm.request_failed" in report
    assert "manifest.json" not in report


def test_publish_uses_unlisted_one_day_paste_and_validates_url(monkeypatch):
    monkeypatch.setenv("PASTEBIN_API_KEY", "test-api-key")
    captured = {}

    class Response:
        text = "https://pastebin.com/Ab12Cd34"

        def raise_for_status(self):
            return None

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["timeout"] == 12.0
            assert kwargs["trust_env"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, data):
            captured["url"] = url
            captured["data"] = data
            return Response()

    monkeypatch.setattr(pastebin.httpx, "AsyncClient", Client)
    report = "ORINOCO AI — REDACTED SUPPORT REPORT\n\nSafe report"
    url = anyio.run(pastebin.publish_pastebin_report, report)

    assert url == "https://pastebin.com/Ab12Cd34"
    assert captured["url"] == pastebin.PASTEBIN_API_URL
    assert captured["data"]["api_dev_key"] == "test-api-key"
    assert captured["data"]["api_paste_private"] == "1"
    assert captured["data"]["api_paste_expire_date"] == "1D"
    assert captured["data"]["api_paste_code"] == report


def test_publish_fails_closed_when_api_key_is_missing(monkeypatch):
    monkeypatch.delenv("PASTEBIN_API_KEY", raising=False)

    with pytest.raises(pastebin.PastebinError, match="not configured"):
        anyio.run(
            pastebin.publish_pastebin_report,
            "ORINOCO AI — REDACTED SUPPORT REPORT\nSafe report",
        )


def test_publish_rejects_unexpected_api_response(monkeypatch):
    monkeypatch.setenv("PASTEBIN_API_KEY", "test-api-key")

    class Response:
        text = "Bad API request, invalid api_dev_key"

        def raise_for_status(self):
            return None

    class Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, data):
            return Response()

    monkeypatch.setattr(pastebin.httpx, "AsyncClient", Client)
    with pytest.raises(pastebin.PastebinError, match="rejected"):
        anyio.run(
            pastebin.publish_pastebin_report,
            "ORINOCO AI — REDACTED SUPPORT REPORT\nSafe report",
        )


def test_publish_rejects_untrusted_or_oversized_content(monkeypatch):
    monkeypatch.setenv("PASTEBIN_API_KEY", "test-api-key")
    with pytest.raises(pastebin.PastebinError, match="format is invalid"):
        anyio.run(pastebin.publish_pastebin_report, "arbitrary user content")
    with pytest.raises(pastebin.PastebinError, match="too large"):
        anyio.run(
            pastebin.publish_pastebin_report,
            "ORINOCO AI — REDACTED SUPPORT REPORT\n" + ("x" * 100001),
        )



def test_pastebin_api_key_is_not_in_diagnostic_configuration(monkeypatch):
    from orinoco import diagnostics

    monkeypatch.setenv("PASTEBIN_API_KEY", "pastebin-secret-must-not-export")
    exported = __import__("json").dumps(diagnostics._safe_configuration_summary())
    assert "pastebin-secret-must-not-export" not in exported
    assert "PASTEBIN_API_KEY" not in exported


def test_preview_token_binds_report_admin_snapshot_and_expiry(monkeypatch):
    monkeypatch.setattr(pastebin, "get_session_secret", lambda: "test-session-secret-that-is-long-enough")
    monkeypatch.setattr(pastebin.time, "time", lambda: 1000)

    report = "ORINOCO AI — REDACTED SUPPORT REPORT\\nReviewed report"
    token = pastebin.create_preview_token(
        report, admin_user_id=42, snapshot_lines=500
    )

    assert pastebin.validate_preview_token(
        token, report, admin_user_id=42, snapshot_lines=500
    )
    assert not pastebin.validate_preview_token(
        token, report, admin_user_id=43, snapshot_lines=500
    )
    assert not pastebin.validate_preview_token(
        token, report, admin_user_id=42, snapshot_lines=2000
    )
    assert not pastebin.validate_preview_token(
        token, report + " edited", admin_user_id=42, snapshot_lines=500
    )

    monkeypatch.setattr(pastebin.time, "time", lambda: 1601)
    assert not pastebin.validate_preview_token(
        token, report, admin_user_id=42, snapshot_lines=500
    )
