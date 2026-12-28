"""Read-only Hetzner inventory adapters.

Hetzner Cloud and Hetzner Robot are separate products with different
credentials, hosts, response envelopes and rate limits; keep them separate.
Only documented GET inventory endpoints are exposed here.
"""
from __future__ import annotations

from typing import Any

import httpx

from .suppliers import SupplierServer


class HetznerInventoryError(RuntimeError):
    """Safe inventory error that never includes credentials or response bodies."""


class HetznerCloudInventoryClient:
    API_URL = "https://api.hetzner.cloud/v1/servers"
    MAX_PAGES = 200
    PAGE_SIZE = 50

    def __init__(self, *, api_token: str, account_ref: str, http_client: httpx.Client | None = None) -> None:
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
        return "hetzner-cloud"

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
                    params={"page": page, "per_page": self.PAGE_SIZE},
                    headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError):
                raise HetznerInventoryError("Hetzner Cloud inventory request failed; check API access and supplier status.") from None
            if not isinstance(payload, dict) or not isinstance(payload.get("servers"), list):
                raise HetznerInventoryError("Hetzner Cloud returned an invalid server inventory response.")
            for item in payload["servers"]:
                records.append(self._normalise_server(item))
            meta = payload.get("meta")
            pagination = meta.get("pagination") if isinstance(meta, dict) else None
            next_page = pagination.get("next_page") if isinstance(pagination, dict) else None
            if next_page is None:
                return tuple(records)
            if isinstance(next_page, bool) or not isinstance(next_page, int) or next_page <= page:
                raise HetznerInventoryError("Hetzner Cloud returned invalid pagination metadata.")
            page = next_page
        raise HetznerInventoryError("Hetzner Cloud inventory exceeded the pagination safety limit.")

    def _normalise_server(self, item: Any) -> SupplierServer:
        if not isinstance(item, dict):
            raise HetznerInventoryError("Hetzner Cloud returned an invalid server record.")
        server_id = item.get("id")
        if isinstance(server_id, bool) or not isinstance(server_id, int) or server_id <= 0:
            raise HetznerInventoryError("Hetzner Cloud server record is missing its service identifier.")
        public_net = item.get("public_net")
        public_net = public_net if isinstance(public_net, dict) else {}
        ipv4 = public_net.get("ipv4")
        ipv4 = ipv4 if isinstance(ipv4, dict) else {}
        ipv6 = public_net.get("ipv6")
        ipv6 = ipv6 if isinstance(ipv6, dict) else {}
        ips = tuple(ip for ip in (ipv4.get("ip"), ipv6.get("ip")) if isinstance(ip, str) and ip.strip())
        datacenter = item.get("datacenter")
        datacenter = datacenter if isinstance(datacenter, dict) else {}
        server_type = item.get("server_type")
        server_type = server_type if isinstance(server_type, dict) else {}
        image = item.get("image")
        image = image if isinstance(image, dict) else {}
        name = item.get("name")
        status = item.get("status")
        if not isinstance(name, str) or not name.strip() or not isinstance(status, str) or not status.strip():
            raise HetznerInventoryError("Hetzner Cloud server record is missing required fields.")
        cpu = server_type.get("cores")
        memory_gib = server_type.get("memory")
        disk_gib = server_type.get("disk")
        return SupplierServer(
            provider=self.provider_id, account_ref=self._account_ref, service_id=str(server_id),
            name=name, status=status, public_ips=ips,
            region=datacenter.get("name") if isinstance(datacenter.get("name"), str) else None,
            product=server_type.get("name") if isinstance(server_type.get("name"), str) else None,
            cpu_count=cpu if isinstance(cpu, int) and not isinstance(cpu, bool) and cpu > 0 else None,
            memory_bytes=int(memory_gib * 1024**3) if isinstance(memory_gib, (int, float)) and not isinstance(memory_gib, bool) and memory_gib > 0 else None,
            disk_bytes=int(disk_gib * 1024**3) if isinstance(disk_gib, (int, float)) and not isinstance(disk_gib, bool) and disk_gib > 0 else None,
            os_name=image.get("os_flavor") if isinstance(image.get("os_flavor"), str) else None,
            os_version=image.get("os_version") if isinstance(image.get("os_version"), str) else None,
        )


class HetznerRobotInventoryClient:
    API_URL = "https://robot-ws.your-server.de/server"

    def __init__(self, *, username: str, password: str, account_ref: str, http_client: httpx.Client | None = None) -> None:
        for value, label in ((username, "username"), (password, "password"), (account_ref, "account_ref")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string.")
        self._auth = (username, password)
        self._account_ref = account_ref
        self._client = http_client or httpx.Client(timeout=15.0, trust_env=False)
        self._owns_client = http_client is None

    @property
    def provider_id(self) -> str:
        return "hetzner-robot"

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def list_servers(self) -> tuple[SupplierServer, ...]:
        try:
            response = self._client.get(self.API_URL, auth=self._auth, headers={"Accept": "application/json"})
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            raise HetznerInventoryError("Hetzner Robot inventory request failed; check webservice credentials and supplier status.") from None
        if not isinstance(payload, list):
            raise HetznerInventoryError("Hetzner Robot returned an invalid server inventory response.")
        return tuple(self._normalise_server(item) for item in payload)

    def _normalise_server(self, item: Any) -> SupplierServer:
        if not isinstance(item, dict) or not isinstance(item.get("server"), dict):
            raise HetznerInventoryError("Hetzner Robot returned an invalid server record.")
        server = item["server"]
        server_id = server.get("server_number")
        if isinstance(server_id, bool) or not isinstance(server_id, int) or server_id <= 0:
            raise HetznerInventoryError("Hetzner Robot server record is missing its service identifier.")
        name = server.get("server_name")
        status = server.get("status")
        if not isinstance(name, str) or not name.strip() or not isinstance(status, str) or not status.strip():
            raise HetznerInventoryError("Hetzner Robot server record is missing required fields.")
        raw_ips = server.get("ip")
        ips = tuple(ip for ip in raw_ips if isinstance(ip, str) and ip.strip()) if isinstance(raw_ips, list) else ()
        main_ip = server.get("server_ip")
        if isinstance(main_ip, str) and main_ip.strip() and main_ip not in ips:
            ips = (main_ip, *ips)
        dc = server.get("dc")
        product = server.get("product")
        return SupplierServer(
            provider=self.provider_id, account_ref=self._account_ref, service_id=str(server_id),
            name=name, status=status, public_ips=ips,
            region=dc if isinstance(dc, str) and dc.strip() else None,
            product=product if isinstance(product, str) and product.strip() else None,
        )
