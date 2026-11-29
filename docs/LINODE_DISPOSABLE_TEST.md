# Disposable Linode acceptance-test runbook (standalone Docker alternative)

**Purpose:** this is an alternative, standalone Docker Compose test path for a temporary Linode VPS. It is not the currently selected Discord/Pterodactyl staging procedure. The current selected path is documented in [Discord Staging Runbook](DISCORD_STAGING.md) and uses the published staging image with Pterodactyl.

**Approval boundary:** do not create the VPS, allocate billable resources, change firewall/network settings, publish an image or begin a paid test until the owner explicitly approves the exact Linode plan, region, estimated hourly cost and maximum test duration. Credit may offset charges but does not remove the need to confirm the spend.

**Current repository staging image:** see the immutable image tag and digest in [README](../README.md) and [Discord Staging Runbook](DISCORD_STAGING.md). The older source SHA and local-build instructions later in this document are an alternative historical standalone workflow; do not use them for the current Pterodactyl/Discord acceptance.

## Test objectives

1. Prove a clean Ubuntu 24.04 host can run Orinoco using standalone Docker Compose.
2. Verify the web application, health/readiness endpoints, first-admin bootstrap, login, user separation, diagnostics and support-bundle redaction.
3. Verify persistent data and settings survive a container restart.
4. If resources permit, pull a small local Ollama model and test one English and one Welsh exchange.
5. Record startup time, peak RAM, disk use, model download size/time, response latency and errors.
6. Shut down and destroy the disposable VPS after results have been reviewed and retained.

This alternative test does not prove Pterodactyl Egg compatibility, Discord/voice operation, public HTTPS/reverse-proxy security or production readiness. Do not use it as a substitute for the current Pterodactyl/Discord test.

## Before provisioning

- [ ] Re-check the current source SHA and required CI check-runs; record the exact SHA.
- [ ] Inspect current Linode/Akamai plan availability, region, hourly rate, disk/network charges and estimated total.
- [ ] Confirm the remaining credit and expiry in the provider account; do not assume credit covers every charge.
- [ ] Agree the exact instance type, region, spend cap and test window with the owner.
- [ ] Use a fresh instance with no unrelated workloads or personal data.
- [ ] Use SSH key authentication; do not enable password login.
- [ ] Do not expose the Orinoco application or Ollama port publicly.
- [ ] Keep secrets, prompts, conversations, memories and documents out of test reports.

## Provisioning and host preparation

Only after the owner approves the exact billable instance:

1. Create a new Ubuntu 24.04 LTS Linode in the agreed region and size.
2. Attach the owner's SSH public key. Record the plan and creation time.
3. Apply provider firewall rules allowing SSH only from the operator's trusted IP where practical.
4. Connect over SSH and confirm OS release and available resources.
5. Install Docker Engine and the Docker Compose plugin using Docker's official Ubuntu instructions. Do not install Pterodactyl or Wings for this alternative standalone path.
6. Record Docker Engine and Compose versions. Confirm adequate free disk before building.

## Source and build

Use a freshly reviewed source commit with required CI checks passing. Do not copy the historical SHA in older examples as though it were current. Do not publish anything to GHCR as part of this alternative test.

Build locally from the exact checked-out source using the repository's current Docker instructions. Keep the environment file owner-readable only and never paste tokens or passwords into shell history, screenshots, logs or chat.

## Verification and teardown

Follow the application, persistence, bootstrap, diagnostics, Welsh/English and backup checks in the current user and operator guides. Record the exact source SHA, environment, model, resource limits and test results.

After the test, stop and delete the disposable instance and any separately billable resources that are no longer required. Powering off may not stop storage or reserved-IP charges. This alternative test does not replace the Discord staging acceptance.
