"""Explicit, privacy-filtered Pastebin publishing for administrator diagnostics."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import time
import zipfile

import httpx

from orinoco.diagnostics import build_support_bundle
from orinoco.auth.sessions import get_session_secret

PASTEBIN_API_URL = "https://pastebin.com/api/api_post.php"
_PASTE_URL = re.compile(r"https://pastebin\.com/[A-Za-z0-9]{8}\Z")
_MAX_PASTE_CHARS = 100_000


class PastebinError(RuntimeError):
    """Safe, user-facing Pastebin publishing failure."""


_PREVIEW_TOKEN_TTL_SECONDS = 600


def create_preview_token(content: str, *, admin_user_id: int, snapshot_lines: int) -> str:
    """Sign the exact preview text for this admin and snapshot size for ten minutes."""
    expires = int(time.time()) + _PREVIEW_TOKEN_TTL_SECONDS
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    payload = f"{admin_user_id}.{snapshot_lines}.{expires}.{digest}"
    signature = hmac.new(
        get_session_secret().encode("utf-8"), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()
    return f"{payload}.{signature}"


def validate_preview_token(
    token: str, content: str, *, admin_user_id: int, snapshot_lines: int
) -> bool:
    """Verify preview integrity, owner, size and expiry without regenerating volatile diagnostics."""
    if not isinstance(token, str) or len(token) > 512:
        return False
    parts = token.split(".")
    if len(parts) != 5:
        return False
    payload = ".".join(parts[:4])
    signature = hmac.new(
        get_session_secret().encode("utf-8"), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, parts[4]):
        return False
    try:
        token_user = int(parts[0])
        token_lines = int(parts[1])
        expires = int(parts[2])
    except ValueError:
        return False
    now = int(time.time())
    if token_user != admin_user_id or token_lines != snapshot_lines:
        return False
    if expires < now or expires > now + _PREVIEW_TOKEN_TTL_SECONDS + 30:
        return False
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return hmac.compare_digest(digest, parts[3])


async def build_pastebin_preview(snapshot_lines: int = 500) -> str:
    """Build a readable report from the exact allowlisted support-bundle files."""
    bundle = await build_support_bundle(snapshot_lines=snapshot_lines)
    try:
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            diagnostics = json.loads(archive.read("diagnostics.json").decode("utf-8"))
            console = archive.read("logs/recent-console.log").decode("utf-8")
    except (KeyError, ValueError, UnicodeDecodeError, zipfile.BadZipFile) as exc:
        raise PastebinError("The redacted diagnostics report could not be prepared.") from exc

    report = (
        "ORINOCO AI — REDACTED SUPPORT REPORT\n"
        "====================================\n"
        "Privacy: allowlisted operational metadata only. No conversations, prompts, replies, "
        "memories, documents, credentials or free-form exception text are included.\n"
        "Console scope: Orinoco application log mirror only; not the Pterodactyl, Ollama "
        "or llama-server supervisor output.\n\n"
        "DIAGNOSTICS (JSON)\n"
        "------------------\n"
        "```json\n"
        f"{json.dumps(diagnostics, ensure_ascii=False, indent=2)}\n"
        "```\n\n"
        "RECENT APPLICATION CONSOLE (REDACTED)\n"
        "--------------------------------------\n"
        "```text\n"
        f"{console.rstrip()}\n"
        "```\n"
    )
    if len(report) > _MAX_PASTE_CHARS:
        # Preserve the beginning of the report and a complete closing fence.
        marker = "\n[Report shortened to fit the Pastebin size limit.]\n"
        report = report[: _MAX_PASTE_CHARS - len(marker) - 8].rsplit("\n", 1)[0]
        report = report.rstrip() + marker + "```\n"
    return report


async def publish_pastebin_report(content: str) -> str:
    """Publish a bounded report as an unlisted, one-day Pastebin paste."""
    from orinoco.operator_credentials import get_operator_secret

    try:
        api_key = get_operator_secret("pastebin_api_key")
    except RuntimeError:
        raise PastebinError("The saved Pastebin key cannot be decrypted; check the master credential encryption key.") from None
    if not api_key:
        raise PastebinError("Pastebin is not configured. An administrator must add the API key in Orinoco Settings.")

    if not isinstance(content, str) or not content.startswith("ORINOCO AI — REDACTED SUPPORT REPORT\n"):
        raise PastebinError("The report format is invalid. Preview the report again.")
    if len(content) > _MAX_PASTE_CHARS:
        raise PastebinError("The report is too large to publish. Choose a smaller console snapshot.")

    payload = {
        "api_dev_key": api_key,
        "api_option": "paste",
        "api_paste_code": content,
        "api_paste_private": "1",  # unlisted; never public
        "api_paste_expire_date": "1D",
        "api_paste_name": "Orinoco redacted support report",
        "api_paste_format": "text",
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, trust_env=False, follow_redirects=False) as client:
            response = await client.post(PASTEBIN_API_URL, data=payload)
            response.raise_for_status()
            returned = response.text.strip()
    except (httpx.HTTPError, OSError) as exc:
        raise PastebinError("Pastebin could not be reached. Your diagnostics have not been shared.") from exc

    if not _PASTE_URL.fullmatch(returned):
        # Do not expose arbitrary API response text: it can contain implementation details.
        raise PastebinError("Pastebin rejected the report. Check the API key and try again.")
    return returned
