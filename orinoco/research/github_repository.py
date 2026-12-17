"""Bounded, read-only research for registered public GitHub repositories."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from orinoco.research.webpage import SafeFetchError, fetch_public_page


@dataclass(frozen=True)
class GitHubRepositoryPage:
    """One bounded repository document with a stable browser provenance URL."""

    url: str
    title: str
    text: str
    revision_timestamp: str | None = None


_DOCUMENT_PATHS = (
    "README.md",
    "README.rst",
    "README.txt",
    "docs/README.md",
    "docs/INSTALL.md",
    "docs/installation.md",
    "docs/CONFIGURATION.md",
    "docs/configuration.md",
    "docs/COMMANDS.md",
    "docs/commands.md",
    "docs/FAQ.md",
    "docs/faq.md",
    "CHANGELOG.md",
)


def _repository_parts(repository_url: str) -> tuple[str, str]:
    """Accept only a canonical public GitHub owner/repository URL."""
    try:
        parsed = urlsplit(repository_url.strip())
        port = parsed.port
    except ValueError:
        raise SafeFetchError("The GitHub repository URL is invalid.") from None
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"github.com", "www.github.com"}
        or port not in {None, 443}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or len(parts) != 2
        or any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part) for part in parts)
        or parts[0] in {".", ".."}
        or parts[1] in {".", ".."}
    ):
        raise SafeFetchError(
            "Register a public GitHub repository URL in the form https://github.com/owner/repository."
        )
    return parts[0], parts[1].removesuffix(".git")


def _metadata_json(raw: str) -> dict[str, object]:
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        raise SafeFetchError("GitHub returned invalid repository metadata.") from None
    if not isinstance(payload, dict) or payload.get("message"):
        raise SafeFetchError("GitHub repository metadata is unavailable or malformed.")
    return payload


async def research_github_repository(
    repository_url: str,
    *,
    max_pages: int = 100,
) -> tuple[list[GitHubRepositoryPage], int]:
    """Fetch a small allowlist of documentation files; never clone or execute code."""
    if isinstance(max_pages, bool) or not 1 <= max_pages <= 250:
        raise ValueError("GitHub repository page budget must be between 1 and 250.")

    owner, repository = _repository_parts(repository_url)
    api_origin = "https://api.github.com/"
    metadata_url = f"{api_origin}repos/{quote(owner, safe='')}/{quote(repository, safe='')}"
    metadata_page = await fetch_public_page(
        metadata_url,
        same_origin_as=api_origin,
        minimum_text_chars=2,
    )
    metadata = _metadata_json(metadata_page.text)
    branch = metadata.get("default_branch")
    if (
        not isinstance(branch, str)
        or not branch
        or len(branch) > 200
        or branch.startswith("/")
        or branch.endswith("/")
        or any(part in {"", ".", ".."} for part in branch.split("/"))
        or not re.fullmatch(r"[A-Za-z0-9._/-]+", branch)
    ):
        raise SafeFetchError("GitHub returned an unsupported default branch name.")

    commit_url = (
        f"{api_origin}repos/{quote(owner, safe='')}/{quote(repository, safe='')}"
        f"/commits/{quote(branch, safe='')}"
    )
    commit_page = await fetch_public_page(
        commit_url,
        same_origin_as=api_origin,
        minimum_text_chars=2,
    )
    commit_payload = _metadata_json(commit_page.text)
    commit_sha = commit_payload.get("sha")
    if not isinstance(commit_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", commit_sha):
        raise SafeFetchError("GitHub did not return a valid commit identity for the default branch.")

    raw_origin = "https://raw.githubusercontent.com/"
    pages: list[GitHubRepositoryPage] = []
    failed = 0
    attempted: set[str] = set()
    for path in _DOCUMENT_PATHS:
        if len(pages) >= max_pages:
            break
        if path in attempted:
            continue
        attempted.add(path)
        encoded_path = "/".join(quote(part, safe="") for part in path.split("/"))
        raw_url = (
            f"{raw_origin}{quote(owner, safe='')}/{quote(repository, safe='')}/"
            f"{commit_sha}/{encoded_path}"
        )
        try:
            fetched = await fetch_public_page(
                raw_url,
                same_origin_as=raw_origin,
                minimum_text_chars=1,
            )
        except SafeFetchError as exc:
            # Missing conventional documentation files are normal for repositories.
            if "HTTP 404" not in str(exc):
                failed += 1
            continue
        pages.append(
            GitHubRepositoryPage(
                url=(
                    f"https://github.com/{quote(owner, safe='')}/{quote(repository, safe='')}"
                    f"/blob/{commit_sha}/{encoded_path}"
                ),
                title=path,
                text=fetched.text[:16000],
            )
        )

    if not pages:
        raise SafeFetchError(
            "No supported README or conventional documentation files were found in this repository."
        )
    return pages[:max_pages], failed
