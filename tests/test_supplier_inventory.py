from __future__ import annotations

import pytest

from orinoco.infrastructure.suppliers import (
    SupplierCapabilities,
    SupplierCapability,
    SupplierProvider,
    SupplierServer,
)


def test_supplier_server_uses_provider_account_and_service_for_identity():
    server = SupplierServer(
        provider=SupplierProvider.LEASEWEB,
        account_ref="primary",
        service_id="srv-123",
        name="game-node-01",
        status="active",
        public_ips=("192.0.2.10",),
        cpu_count=8,
        memory_bytes=32 * 1024**3,
    )
    assert server.stable_key == "leaseweb:primary:srv-123"


def test_server_identity_does_not_depend_on_ip_or_hostname():
    first = SupplierServer(
        provider=SupplierProvider.ONEPROVIDER, account_ref="account-a",
        service_id="vm-7", name="old-name", status="running",
        public_ips=("192.0.2.20",),
    )
    second = SupplierServer(
        provider=SupplierProvider.ONEPROVIDER, account_ref="account-a",
        service_id="vm-7", name="new-name", status="running",
        public_ips=("192.0.2.21",),
    )
    assert first.stable_key == second.stable_key


def test_capabilities_are_explicitly_account_scoped():
    capabilities = SupplierCapabilities(
        provider=SupplierProvider.LEASEWEB,
        account_ref="primary",
        available=frozenset({SupplierCapability.INVENTORY_READ}),
    )
    assert capabilities.supports(SupplierCapability.INVENTORY_READ)
    assert not capabilities.supports(SupplierCapability.PROVISION)


@pytest.mark.parametrize(
    "overrides",
    [
        {"account_ref": ""},
        {"service_id": " "},
        {"cpu_count": 0},
        {"memory_bytes": -1},
        {"disk_bytes": True},
        {"public_ips": ["192.0.2.1"]},
    ],
)
def test_server_rejects_invalid_inventory_fields(overrides):
    values = {
        "provider": SupplierProvider.LEASEWEB,
        "account_ref": "primary",
        "service_id": "srv-1",
        "name": "node",
        "status": "active",
    }
    values.update(overrides)
    with pytest.raises(ValueError):
        SupplierServer(**values)


def test_capability_record_requires_account_reference():
    with pytest.raises(ValueError):
        SupplierCapabilities(
            provider=SupplierProvider.ONEPROVIDER,
            account_ref="",
        )


def test_server_rejects_invalid_public_ip_and_provider():
    with pytest.raises(ValueError, match="valid IP"):
        SupplierServer(
            provider=SupplierProvider.LEASEWEB, account_ref="primary",
            service_id="srv-2", name="node", status="active",
            public_ips=("not-an-ip",),
        )
    with pytest.raises(ValueError, match="lowercase provider slug"):
        SupplierServer(
            provider="INVALID PROVIDER", account_ref="primary",
            service_id="srv-2", name="node", status="active",
        )


def test_capabilities_reject_untyped_capability_values():
    with pytest.raises(ValueError, match="SupplierCapability"):
        SupplierCapabilities(
            provider=SupplierProvider.LEASEWEB,
            account_ref="primary",
            available=frozenset({"power_actions"}),
        )
