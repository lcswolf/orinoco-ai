"""Read-only Akamai Cloud (Linode) instance inventory adapter.

Uses the documented v4 GET /linode/instances endpoint with a narrowly
scoped Personal Access Token (linodes:read_only). No mutations are exposed.
"""
from __future__ import annotations

from typing import Any

import httpx

from .suppliers import SupplierServer


class LinodeInventoryError(RuntimeError):
    """Safe inventory error without API tokens or response bodies."""


class LinodeInventoryClient:
    API_URL = "https://api.linode.com/v4/linode/instances"
    PAGE_SIZE = 100
    MAX_PAGES = 200

    def __init__(
        self,
        *,
        api_token: str,
        account_ref: str,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not isinstance(api_token, str) or not api_token.strip():
            raise ValueError("api_token must be a non-empty string.")
        if not isinstance(account_ref, str) or not account_ref.strip():
            raise ValueError("account_ref must be a non-empty string.")
        self._token = api_token
        self._account_ref = account_ref
        self._client = http_client or httpx.Client(timeout=15.0, trust_env=False)
        self._owns_client = http_client is None

    @property
    def provider_id(self) -> str:
        return "akamai-cloud"

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def list_servers(self) -> tuple[SupplierServer, ...]:
        records: list[SupplierServer] = []
        page = 1
        for _ in range(self.MAX_PAGES):
            try:
                response = self._client.get(
                    self.API_URL,
                    params={"page": page, "page_size": self.PAGE_SIZE},
                    headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError):
                raise LinodeInventoryError(
                    "Akamai Cloud inventory request failed; check token permissions and account status."
                ) from None

            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise LinodeInventoryError("Akamai Cloud returned an invalid instance inventory response.")
            for item in payload["data"]:
                records.append(self._normalise_server(item))

            pages = payload.get("pages")
            if pages is not None and (
                isinstance(pages, bool) or not isinstance(pages, int) or pages < 1
            ):
                raise LinodeInventoryError("Akamai Cloud returned invalid pagination metadata.")
            if pages is not None and page >= pages:
                return tuple(records)
            if pages is None and len(payload["data"]) < self.PAGE_SIZE:
                return tuple(records)
            page += 1
        raise LinodeInventoryError("Akamai Cloud inventory exceeded the pagination safety limit.")

    def _normalise_server(self, item: Any) -> SupplierServer:
        if not isinstance(item, dict):
            raise LinodeInventoryError("Akamai Cloud returned an invalid instance record.")
        instance_id = item.get("id")
        if isinstance(instance_id, bool) or not isinstance(instance_id, int) or instance_id <= 0:
            raise LinodeInventoryError("Akamai Cloud instance is missing its service identifier.")
        label = item.get("label")
        status = item.get("status")
        if not isinstance(label, str) or not label.strip() or not isinstance(status, str) or not status.strip():
            raise LinodeInventoryError("Akamai Cloud instance is missing required fields.")
        ipv4 = item.get("ipv4")
        ips = tuple(address for address in ipv4 if isinstance(address, str) and address.strip()) if isinstance(ipv4, list) else ()
        ipv6 = item.get("ipv6")
        if isinstance(ipv6, str) and ipv6.strip():
            ips = (*ips, ipv6.split("/", 1)[0])
        region = item.get("region")
        specs = item.get("specs")
        specs = specs if isinstance(specs, dict) else {}
        memory_mb = specs.get("memory")
        disk_mb = specs.get("disk")
        vcpus = specs.get("vcpus")
        image = item.get("image")
        return SupplierServer(
            provider=self.provider_id,
            account_ref=self._account_ref,
            service_id=str(instance_id),
            name=label,
            status=status,
            public_ips=ips,
            region=region if isinstance(region, str) and region.strip() else None,
            product=item.get("type") if isinstance(item.get("type"), str) and item.get("type").strip() else None,
            cpu_count=vcpus if isinstance(vcpus, int) and not isinstance(vcpus, bool) and vcpus > 0 else None,
            memory_bytes=memory_mb * 1024**2 if isinstance(memory_mb, int) and not isinstance(memory_mb, bool) and memory_mb > 0 else None,
            disk_bytes=disk_mb * 1024**2 if isinstance(disk_mb, int) and not isinstance(disk_mb, bool) and disk_mb > 0 else None,
            os_name=image if isinstance(image, str) and image.strip() else None,
        )
