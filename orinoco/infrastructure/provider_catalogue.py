"""Curated directory of infrastructure providers and official API references.

This directory is discovery metadata, not an assertion that an adapter exists
or that an account has access to every listed API. Account capabilities must
be verified independently when credentials are connected.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ProviderFamily(StrEnum):
    DEDICATED_AND_CLOUD = "dedicated_and_cloud"
    DEDICATED = "dedicated"
    CLOUD = "cloud"
    HYPERSCALER = "hyperscaler"


class IntegrationStage(StrEnum):
    ADAPTER_AVAILABLE = "adapter_available"
    CONTRACT_ONLY = "contract_only"
    RESEARCH_REQUIRED = "research_required"


@dataclass(frozen=True, slots=True)
class ProviderDirectoryEntry:
    provider_id: str
    display_name: str
    family: ProviderFamily
    integration_stage: IntegrationStage
    api_documentation: tuple[str, ...]
    inventory_api_verified: bool
    notes: str = ""


# Official API references only. Entries marked research_required must not be
# called until endpoint, auth, pagination and response schemas are verified.
PROVIDER_DIRECTORY: tuple[ProviderDirectoryEntry, ...] = (
    ProviderDirectoryEntry(
        "leaseweb", "Leaseweb", ProviderFamily.DEDICATED_AND_CLOUD,
        IntegrationStage.ADAPTER_AVAILABLE,
        ("https://developer.leaseweb.com/docs/",),
        True, "Read-only Bare Metal inventory adapter.",
    ),
    ProviderDirectoryEntry(
        "oneprovider", "OneProvider", ProviderFamily.DEDICATED,
        IntegrationStage.CONTRACT_ONLY,
        ("https://oneprovider.com/en/api-overview?language=en",),
        True, "Public overview documents GET server list and server info; detailed API access must be requested in OnePanel.",
    ),
    ProviderDirectoryEntry(
        "hetzner-cloud", "Hetzner Cloud", ProviderFamily.CLOUD,
        IntegrationStage.ADAPTER_AVAILABLE,
        ("https://docs.hetzner.cloud/reference/cloud",),
        True, "Project-scoped API tokens; cloud inventory is separate from Hetzner Robot dedicated-server APIs.",
    ),
    ProviderDirectoryEntry(
        "hetzner-robot", "Hetzner Robot (Dedicated)", ProviderFamily.DEDICATED,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://robot.hetzner.com/doc/webservice/en.html",),
        True, "Separate Robot Webservice uses HTTPS Basic Auth and GET /server for inventory; dedicated-server API is separate from Hetzner Cloud.",
    ),
    ProviderDirectoryEntry(
        "ovhcloud", "OVHcloud", ProviderFamily.DEDICATED_AND_CLOUD,
        IntegrationStage.ADAPTER_AVAILABLE,
        ("https://docs.ovhcloud.com/en/guides/manage-and-operate/api/first-steps", "https://docs.ovhcloud.com/en/guides/manage-and-operate/api/apiv2"),
        True, "Read-only dedicated-server v1 inventory adapter using the documented three-key request signature. v2 cursor pagination is a separate API branch.",
    ),
    ProviderDirectoryEntry(
        "digitalocean", "DigitalOcean", ProviderFamily.CLOUD,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://docs.digitalocean.com/reference/api/reference/droplets/",),
        True, "Droplet inventory API documented; cloud-focused rather than dedicated bare metal.",
    ),
    ProviderDirectoryEntry(
        "akamai-cloud", "Akamai Cloud (Linode)", ProviderFamily.CLOUD,
        IntegrationStage.ADAPTER_AVAILABLE,
        ("https://techdocs.akamai.com/linode-api/reference/get-linode-instances", "https://techdocs.akamai.com/linode-api/reference/get-started"),
        True, "Read-only Linode instance inventory adapter; Personal Access Token should use linodes:read_only.",
    ),
    ProviderDirectoryEntry(
        "scaleway", "Scaleway", ProviderFamily.DEDICATED_AND_CLOUD,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://www.scaleway.com/en/developers/api/", "https://www.scaleway.com/en/developers/api/instance"),
        True, "Zoned APIs; inventory must be queried per zone.",
    ),
    ProviderDirectoryEntry(
        "phoenixnap-bmc", "phoenixNAP Bare Metal Cloud", ProviderFamily.DEDICATED,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://phoenixnap.com/doc/api",),
        True, "OAuth 2.0 API with separate server, network and IP resources.",
    ),
    ProviderDirectoryEntry(
        "hivelocity", "Hivelocity", ProviderFamily.DEDICATED,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://developers.hivelocity.net/reference/introduction",),
        False, "OpenAPI-based API; confirm account scopes and inventory endpoints.",
    ),
    ProviderDirectoryEntry(
        "aws-ec2", "Amazon Web Services EC2", ProviderFamily.HYPERSCALER,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstances.html",),
        True, "Read-only DescribeInstances operation; broad IAM permissions must be avoided.",
    ),
    ProviderDirectoryEntry(
        "azure-compute", "Microsoft Azure Compute", ProviderFamily.HYPERSCALER,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://learn.microsoft.com/en-us/rest/api/compute/virtualmachines/list",),
        True, "Subscription/resource-group scoped VM listing with nextLink pagination.",
    ),
    ProviderDirectoryEntry(
        "google-compute", "Google Cloud Compute Engine", ProviderFamily.HYPERSCALER,
        IntegrationStage.RESEARCH_REQUIRED,
        ("https://docs.cloud.google.com/compute/docs/instances/get-list",),
        True, "Project and zone-aware inventory; aggregate listing is available.",
    ),
)


def get_provider(provider_id: str) -> ProviderDirectoryEntry:
    """Return a provider directory entry by stable provider ID."""
    for entry in PROVIDER_DIRECTORY:
        if entry.provider_id == provider_id:
            return entry
    raise KeyError(f"unknown infrastructure provider '{provider_id}'.")


def list_providers() -> tuple[ProviderDirectoryEntry, ...]:
    """Return the curated provider directory in display order."""
    return PROVIDER_DIRECTORY
