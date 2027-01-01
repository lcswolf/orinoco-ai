# Orinoco version history

This file records user-visible additions, fixes, operational changes and known limitations for each Orinoco beta. Release entries identify the source commit and published image where verified. A merged change is not considered released until its image publication is confirmed.

## Unreleased (next beta candidate)

### Added
- **Support knowledge administration beyond 200 entries** (#536): the admin catalogue can load the full supported knowledge-store capacity of 1,000 entries, and save/read-back works for older entries beyond the former 200-entry window.
- **Guarded Pterodactyl backup primitives** (#537): added allowlisted backup inventory and creation operations, plus deletion that requires explicit confirmation for the exact backup UUID.
- **Preserve public Host Worker trust identity in application backups** ([PR #538](https://github.com/lcswolf/orinoco-ai/pull/538)): new manifests record the validated public offline-root certificate and SHA-256 fingerprint when the isolated signer is available, or an explicit unavailable state otherwise. Signer private keys, revocation ledger and CRL remain outside application backups; this metadata does not activate trust or make Host Worker production-ready.
- **Deterministic Discord game discovery** ([PR #539](https://github.com/lcswolf/orinoco-ai/pull/539)): broad English and Welsh game-availability questions now receive a concise exploratory shortlist and the requested follow-up without invoking local model inference. Named-game availability remains on the existing catalogue/review path; this does not claim that listed titles are installed or ready to deploy.

### Safety and limitations
- Backup creation is asynchronous: callers must poll and verify completion before relying on a backup.
- The backup adapter does not enable customer-facing update/reinstall flows, automatic deletion of old backups, or proceeding without a verified backup. Those require a separately reviewed orchestrator with ownership/permission revalidation, explicit per-operation confirmation and audit records.
- No existing customer backups are deleted by these changes.
- Host Worker remains a separately versioned privileged component. Its live disposable-host acceptance, independent release archives and pinned archive digests remain outstanding; production enrolment must remain disabled until those gates pass.

### Verification
- PR #536 exact-head Python tests passed; container and Ubuntu 24.04 Host Worker install/recovery/rollback checks passed.
- PR #537 exact-head Python tests passed; container and Ubuntu 24.04 Host Worker install/recovery/rollback checks passed.
- PR #538 exact-head Python tests and dependency audits passed; container build/smoke and Ubuntu 24.04 Host Worker install/recovery/rollback checks passed. Merged to main as `0eba4963433ef94b5885462de5757ba743b7b3b0`.
- Post-merge main Python tests and CodeQL analyses passed for the PR #538 mainline update.
- PR #539 exact-head Python tests, container build/service smoke and Ubuntu 24.04 Host Worker install/recovery/rollback checks passed before merge. Merged to main as `372ddb199b13beb9a52310e3abba9ae6d1fe48d8`.
- The next-beta image has not been verified or claimed here.

## 0.1.0-beta.50

**Published image source commit:** `0bc20d36cf91769027b14b2f2987b57251fe2d61`

**Container image:** `ghcr.io/lcswolf/orinoco-ai:beta`  
**Immutable image digest:** `sha256:22ee936932afdd89d8e3a6721d9d8925003e14de10d06c469c0d4ea07343b81b`

### Added
- Integrated the separately versioned Host Worker 0.3.0 and isolated signer foundations: secure one-time pairing, mTLS heartbeats, certificate renewal/revocation and the admin Test Centre.
- Added bounded, receive-only Pterodactyl console snapshot transport. It checks the authenticated customer's exact server and `websocket.connect` permission before obtaining short-lived credentials, emits only documented authentication/log events, and bounds/redacts captured output.
- Added game availability review boundaries: an upstream catalogue name match is only a candidate and is not treated as a validated, approved, imported or tested game definition.
- Added aggregate local direct-lookup timing for exact/high-confidence lexical support-knowledge lookups, with average lookup time exposed in admin metrics. This measures local lookup duration, not end-to-end latency or time saved.

### Fixed / clarified
- Kept privileged Host Worker installation separate from the main application; the Orinoco web process does not receive root credentials or execute privileged host operations.
- Clarified customer-facing game availability wording to indicate when a source is found and an administrator review is still pending.

### Known limitations at beta.50
- Console transport is a foundation only; customer-request consent, active owner-approval revalidation and private Discord DM delivery are still required.
- Host Worker live disposable-host acceptance and independently published, digest-pinned worker/signer release archives remain outstanding.
- Broader support-knowledge retrieval, trusted-source freshness, Welsh/English quality and adaptive routing remain in progress.

---

## Versioning and entry rules

- Keep one section per published beta, newest first.
- Use **Added**, **Changed**, **Fixed**, **Security**, **Known limitations** and **Verification** headings where applicable.
- Link each entry to its PR/issue and record the source commit.
- Record the exact container tag and immutable digest only after publication has succeeded.
- Keep unreleased merged work under **Unreleased**; move it into a numbered beta section only when that beta image is verified.
- Distinguish automated CI results from live installation, pairing, Panel/Wings and customer workflow acceptance.
