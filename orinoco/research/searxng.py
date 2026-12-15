"""Bounded SearXNG client with ordered public-instance failover."""

from __future__ import annotations

import ipaddress
import re
import time
from urllib.parse import urlparse

import httpx

from orinoco.runtime_settings import get_runtime_setting


class SearchUnavailable(RuntimeError):
    """Raised when web search is disabled or every configured service fails."""


# A process-local circuit breaker keeps a broken public instance from delaying
# every query. Entries expire automatically and are never persisted.
_FAILED_UNTIL: dict[str, float] = {}
_FAILURE_COOLDOWN_SECONDS = 60.0


def _configured_endpoints(value: object) -> list[str]:
    """Parse a single URL or a comma/newline-separated ordered URL pool."""
    if not isinstance(value, str):
        return []
    endpoints: list[str] = []
    for candidate in re.split(r"[,\n\r]+", value):
        endpoint = candidate.strip().rstrip("/")
        if not endpoint or endpoint in endpoints:
            continue
        try:
            parsed = urlparse(endpoint)
            _ = parsed.port
        except ValueError as exc:
            raise SearchUnavailable("One of the configured SearXNG URLs is invalid.") from exc
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise SearchUnavailable("Each SearXNG URL must be a valid HTTP or HTTPS service address without credentials, query parameters or fragments.")
        endpoints.append(endpoint)
    if len(endpoints) > 10:
        raise SearchUnavailable("Configure no more than 10 SearXNG instances.")
    return endpoints


class SearXNGClient:
    """Query configured SearXNG instances in order, failing over on service errors."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Validate the configured endpoint pool and prepare bounded HTTP clients."""
        if not bool(get_runtime_setting("modules.web_research")):
            raise SearchUnavailable("Web search is disabled by the administrator.")
        configured = (
            str(get_runtime_setting("research.searxng_url"))
            if base_url is None
            else base_url
        )
        self.base_urls = _configured_endpoints(configured)
        if not self.base_urls:
            raise SearchUnavailable("Web search has not been configured by the administrator.")
        self._transport = transport
        self._clients: dict[str, httpx.AsyncClient] = {}

    def _client_for(self, endpoint: str) -> httpx.AsyncClient:
        client = self._clients.get(endpoint)
        if client is None:
            client = httpx.AsyncClient(
                base_url=endpoint,
                timeout=httpx.Timeout(10.0, connect=4.0),
                follow_redirects=False,
                trust_env=False,
                transport=self._transport,
                headers={"Accept": "application/json", "User-Agent": "Orinoco/0.1"},
            )
            self._clients[endpoint] = client
        return client

    async def search(self, query: str, *, limit: int = 5) -> list[dict[str, str]]:
        """Return validated results, trying the next instance after a service failure."""
        clean_query = " ".join(query.split())
        if len(clean_query) < 3 or len(clean_query) > 300:
            raise ValueError("Search queries must be between 3 and 300 characters.")

        now = time.monotonic()
        available = [
            endpoint for endpoint in self.base_urls
            if _FAILED_UNTIL.get(endpoint, 0.0) <= now
        ]
        # If every instance is cooling down, probe the primary again rather than
        # leaving search unavailable indefinitely.
        endpoints = available or self.base_urls
        last_error: Exception | None = None

        for endpoint in endpoints:
            try:
                response = await self._client_for(endpoint).get(
                    "/search",
                    params={"q": clean_query, "format": "json", "categories": "general"},
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("Invalid SearXNG response.")
            except (httpx.HTTPError, ValueError) as exc:
                _FAILED_UNTIL[endpoint] = time.monotonic() + _FAILURE_COOLDOWN_SECONDS
                last_error = exc
                continue

            _FAILED_UNTIL.pop(endpoint, None)
            raw_results = payload.get("results", [])
            results: list[dict[str, str]] = []
            if not isinstance(raw_results, list):
                raw_results = []
            for item in raw_results:
                if not isinstance(item, dict):
                    continue
                url = item.get("url")
                if not isinstance(url, str):
                    continue
                try:
                    parsed = urlparse(url)
                    hostname_value = parsed.hostname
                    _ = parsed.port
                except ValueError:
                    continue
                if parsed.scheme not in {"http", "https"} or not hostname_value:
                    continue
                if parsed.username or parsed.password:
                    continue
                hostname = hostname_value.rstrip(".").lower()
                if hostname == "localhost" or hostname.endswith((
                    ".localhost", ".local", ".internal", ".lan", ".home.arpa",
                    ".test", ".example", ".invalid",
                )):
                    continue
                try:
                    address = ipaddress.ip_address(hostname)
                except ValueError:
                    address = None
                if address is not None and not address.is_global:
                    continue
                title = " ".join(str(item.get("title") or "Untitled result").split())[:240]
                content = " ".join(str(item.get("content") or "").split())[:700]
                result = {
                    "title": title,
                    "url": url,
                    "content": content,
                    "engine": "SearXNG",
                }
                published_date = item.get("publishedDate") or item.get("published_date")
                if isinstance(published_date, str) and published_date.strip():
                    result["published_date"] = " ".join(published_date.split())[:80]
                results.append(result)
                if len(results) >= max(1, min(limit, 8)):
                    break
            return results

        raise SearchUnavailable(
            "All configured SearXNG instances are temporarily unavailable."
        ) from last_error

    async def aclose(self) -> None:
        """Release every underlying HTTP connection pool."""
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()
