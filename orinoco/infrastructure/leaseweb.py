"""Read-only Leaseweb Dedicated Server inventory adapter.

Uses the documented Bare Metal list endpoint only. No power, reinstall,
provisioning, ordering, or other supplier mutations are exposed here.
"""
from __future__ import annotations

from typing import Any

import httpx

from .suppliers import SupplierProvider, SupplierServer


class LeasewebInventoryError(RuntimeError):
    """Safe, non-secret-bearing supplier inventory error."""


class LeasewebInventoryClient:
    """Fetch and normalise Leaseweb inventory using an explicitly supplied key."""

    API_URL = "https://api.leaseweb.com/bareMetals/v2/servers"
    DEFAULT_PAGE_SIZE = 100
    MAX_PAGES = 100

    def __init__(
        self,
        *,
        api_key: str,
        account_ref: str,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("api_key must be a non-empty string.")
        if not isinstance(account_ref, str) or not account_ref.strip():
            raise ValueError("account_ref must be a non-empty string.")
        self._api_key = api_key
        self._account_ref = account_ref
        self._client = http_client or httpx.Client(timeout=15.0, trust_env=False)
        self._owns_client = http_client is None

    @property
    def provider_id(self) -> str:
        return "leaseweb"

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def list_servers(self) -> tuple[SupplierServer, ...]:
        """Return all pages of dedicated-server inventory as sanitised records."""
        records: list[SupplierServer] = []
        offset = 0
        for _ in range(self.MAX_PAGES):
            try:
                response = self._client.get(
                    self.API_URL,
                    params={"limit": self.DEFAULT_PAGE_SIZE, "offset": offset},
                    headers={"X-LSW-Auth": self._api_key, "Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                # Never propagate response bodies or request headers into logs/errors.
                raise LeasewebInventoryError(
                    "Leaseweb inventory request failed; check API access and supplier status."
                ) from None

            if not isinstance(payload, dict) or not isinstance(payload.get("servers"), list):
                raise LeasewebInventoryError("Leaseweb returned an invalid server inventory response.")

            page = payload["servers"]
            for item in page:
                records.append(self._normalise_server(item))

            metadata = payload.get("_metadata")
            total = metadata.get("totalCount") if isinstance(metadata, dict) else None
            offset += len(page)
            if not page or len(page) < self.DEFAULT_PAGE_SIZE:
                return tuple(records)
            if isinstance(total, int) and offset >= total:
                return tuple(records)

        raise LeasewebInventoryError("Leaseweb inventory exceeded the configured pagination safety limit.")

    def _normalise_server(self, item: Any) -> SupplierServer:
        if not isinstance(item, dict):
            raise LeasewebInventoryError("Leaseweb returned an invalid server record.")
        server_id = item.get("id")
        if not isinstance(server_id, (str, int)) or isinstance(server_id, bool):
            raise LeasewebInventoryError("Leaseweb server record is missing its service identifier.")

        contract = item.get("contract")
        contract = contract if isinstance(contract, dict) else {}
        location = item.get("location")
        location = location if isinstance(location, dict) else {}
        interfaces = item.get("networkInterfaces")
        interfaces = interfaces if isinstance(interfaces, dict) else {}
        public_network = interfaces.get("public")
        public_network = public_network if isinstance(public_network, dict) else {}

        ip_value = public_network.get("ip")
        ips = (ip_value,) if isinstance(ip_value, str) and ip_value.strip() else ()
        name_value = contract.get("reference")
        name = name_value.strip() if isinstance(name_value, str) and name_value.strip() else f"Leaseweb server {server_id}"
        status_value = contract.get("deliveryStatus") or contract.get("status") or "unknown"
        site = location.get("site")
        return SupplierServer(
            provider=SupplierProvider.LEASEWEB,
            account_ref=self._account_ref,
            service_id=str(server_id),
            name=name,
            status=str(status_value),
            public_ips=ips,
            region=site if isinstance(site, str) and site.strip() else None,
        )
