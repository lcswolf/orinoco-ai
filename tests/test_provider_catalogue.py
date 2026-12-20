from __future__ import annotations

import pytest

from orinoco.infrastructure.provider_catalogue import (
    IntegrationStage,
    PROVIDER_DIRECTORY,
    get_provider,
    list_providers,
)


def test_provider_directory_contains_major_cloud_and_bare_metal_families():
    entries = list_providers()
    ids = {entry.provider_id for entry in entries}

    assert {"leaseweb", "oneprovider", "hetzner-cloud", "hetzner-robot", "ovhcloud"} <= ids
    assert {"digitalocean", "akamai-cloud", "scaleway", "phoenixnap-bmc", "hivelocity"} <= ids
    assert {"aws-ec2", "azure-compute", "google-compute"} <= ids


def test_provider_directory_ids_are_unique_and_docs_are_official_https_urls():
    entries = list_providers()
    ids = [entry.provider_id for entry in entries]

    assert len(ids) == len(set(ids))
    for entry in entries:
        assert entry.api_documentation
        assert all(url.startswith("https://") for url in entry.api_documentation)


def test_provider_directory_does_not_claim_future_adapters_are_available():
    for entry in PROVIDER_DIRECTORY:
        if entry.provider_id not in {"leaseweb", "hetzner-cloud", "hetzner-robot", "ovhcloud", "akamai-cloud"}:
            assert entry.integration_stage != IntegrationStage.ADAPTER_AVAILABLE


def test_provider_directory_lookup_and_unknown_provider():
    assert get_provider("hetzner-cloud").display_name == "Hetzner Cloud"
    with pytest.raises(KeyError, match="unknown infrastructure provider"):
        get_provider("not-a-real-provider")
