from __future__ import annotations

import pytest

from orinoco.infrastructure.registry import SupplierAdapterRegistry
from orinoco.infrastructure.suppliers import SupplierProvider, SupplierServer


class FakeSupplier:
    provider_id = "future-provider"

    def list_servers(self):
        return (
            SupplierServer(
                provider="future-provider",
                account_ref="account-1",
                service_id="service-9",
                name="future-node",
                status="active",
            ),
        )


def test_registry_accepts_a_new_supplier_without_changing_core_enum():
    registry = SupplierAdapterRegistry()
    adapter = FakeSupplier()

    registry.register(adapter)

    assert registry.get("future-provider") is adapter
    assert registry.provider_ids() == ("future-provider",)
    assert adapter.list_servers()[0].stable_key == "future-provider:account-1:service-9"


def test_registry_rejects_duplicate_supplier_ids():
    registry = SupplierAdapterRegistry()
    registry.register(FakeSupplier())

    with pytest.raises(ValueError, match="already registered"):
        registry.register(FakeSupplier())


def test_registry_rejects_invalid_adapter_id_and_interface():
    registry = SupplierAdapterRegistry()

    class BadId:
        provider_id = "Not A Valid Slug"

        def list_servers(self):
            return ()

    with pytest.raises(ValueError, match="lowercase provider slug"):
        registry.register(BadId())

    class MissingMethod:
        provider_id = "missing-method"

    with pytest.raises(TypeError, match="inventory interface"):
        registry.register(MissingMethod())


def test_supplier_identity_supports_future_provider_slugs():
    server = SupplierServer(
        provider="new-supplier",
        account_ref="main",
        service_id="instance-1",
        name="node",
        status="active",
    )

    assert server.stable_key == "new-supplier:main:instance-1"


def test_supplier_identity_rejects_invalid_provider_slug():
    with pytest.raises(ValueError, match="provider"):
        SupplierServer(
            provider="INVALID PROVIDER",
            account_ref="main",
            service_id="instance-1",
            name="node",
            status="active",
        )


def test_existing_provider_enum_remains_compatible():
    server = SupplierServer(
        provider=SupplierProvider.LEASEWEB,
        account_ref="main",
        service_id="server-1",
        name="node",
        status="active",
    )

    assert server.stable_key == "leaseweb:main:server-1"
