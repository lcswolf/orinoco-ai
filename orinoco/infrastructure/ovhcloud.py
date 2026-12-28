"""Read-only OVHcloud API v1 inventory adapter for dedicated servers.

OVHcloud API v1 uses its documented three-key request-signature scheme.
The adapter deliberately exposes only GET /auth/time, GET /dedicated/server
and GET /dedicated/server/{serviceName}; it never performs mutations.
"""
from __future__ import annotations

from hashlib import sha1
from typing import Any
from urllib.parse import quote

import httpx

from .suppliers import SupplierServer


class OVHcloudInventoryError(RuntimeError):
    """Safe OVHcloud error without credentials, signatures or response bodies."""


OVH_ENDPOINTS = {
    "eu": "https://eu.api.ovh.com/1.0",
    "ca": "https://ca.api.ovh.com/1.0",
    "us": "https://api.us.ovhcloud.com/1.0",
}


class OVHcloudDedicatedInventoryClient:
    """Read dedicated-server inventory from one OVHcloud account/region."""

    MAX_SERVERS = 1000

    def __init__(
        self,
        *,
        application_key: str,
        application_secret: str,
        consumer_key: str,
        account_ref: str,
        region: str = "eu",
        http_client: httpx.Client | None = None,
    ) -> None:
        for value, label in (
            (application_key, "application_key"),
            (application_secret, "application_secret"),
            (consumer_key, "consumer_key"),
            (account_ref, "account_ref"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string.")
        if region not in OVH_ENDPOINTS:
            raise ValueError("region must be one of: eu, ca, us.")
        self._application_key = application_key
        self._application_secret = application_secret
        self._consumer_key = consumer_key
        self._account_ref = account_ref
        self._base_url = OVH_ENDPOINTS[region]
        self._client = http_client or httpx.Client(timeout=15.0, trust_env=False)
        self._owns_client = http_client is None

    @property
    def provider_id(self) -> str:
        return "ovhcloud"

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _request_get(self, path: str) -> Any:
        url = f"{self._base_url}{path}"
        try:
            time_response = self._client.get(
                f"{self._base_url}/auth/time",
                headers={"Accept": "application/json"},
            )
            time_response.raise_for_status()
            timestamp = time_response.json()
            if isinstance(timestamp, bool) or not isinstance(timestamp, int):
                raise OVHcloudInventoryError("OVHcloud returned an invalid API timestamp.")
            body = ""
            signature_payload = "+".join((
                self._application_secret, self._consumer_key, "GET", url, body, str(timestamp)
            ))
            signature = "$1$" + sha1(signature_payload.encode("utf-8")).hexdigest()
            response = self._client.get(
                url,
                headers={
                    "Accept": "application/json",
                    "X-Ovh-Application": self._application_key,
                    "X-Ovh-Consumer": self._consumer_key,
                    "X-Ovh-Timestamp": str(timestamp),
                    "X-Ovh-Signature": signature,
                },
            )
            response.raise_for_status()
            return response.json()
        except OVHcloudInventoryError:
            raise
        except (httpx.HTTPError, ValueError):
            raise OVHcloudInventoryError(
                "OVHcloud inventory request failed; check API credentials, region, permissions and supplier status."
            ) from None

    def list_servers(self) -> tuple[SupplierServer, ...]:
        """List service names, then read each dedicated server's safe details."""
        names = self._request_get("/dedicated/server")
        if not isinstance(names, list) or len(names) > self.MAX_SERVERS:
            raise OVHcloudInventoryError("OVHcloud returned an invalid or oversized dedicated-server list.")
        records: list[SupplierServer] = []
        for name in names:
            if not isinstance(name, str) or not name.strip() or len(name) > 255:
                raise OVHcloudInventoryError("OVHcloud returned an invalid dedicated-server identifier.")
            detail = self._request_get(f"/dedicated/server/{quote(name, safe='')}")
            records.append(self._normalise_server(name, detail))
        return tuple(records)

    def _normalise_server(self, service_name: str, item: Any) -> SupplierServer:
        if not isinstance(item, dict):
            raise OVHcloudInventoryError("OVHcloud returned an invalid dedicated-server detail record.")
        state = item.get("state")
        if not isinstance(state, str) or not state.strip():
            state = "unknown"
        ip_value = item.get("ip")
        ips = (ip_value,) if isinstance(ip_value, str) and ip_value.strip() else ()
        product = item.get("commercialRange")
        region = item.get("datacenter")
        os_value = item.get("os")
        os_name = os_value if isinstance(os_value, str) and os_value.strip() else None
        return SupplierServer(
            provider=self.provider_id,
            account_ref=self._account_ref,
            service_id=service_name,
            name=service_name,
            status=state,
            public_ips=ips,
            region=region if isinstance(region, str) and region.strip() else None,
            product=product if isinstance(product, str) and product.strip() else None,
            os_name=os_name,
        )
