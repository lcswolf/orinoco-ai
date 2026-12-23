# Host Worker Test Centre

## Status

This document defines the first integration stage tracked by [issue #473](https://github.com/lcswolf/orinoco-ai/issues/473). It is an implementation contract, not a claim that remote worker pairing or UI controls are already available.

The local-only Ubuntu 24.04 worker foundation is tracked in [PR #472](https://github.com/lcswolf/orinoco-ai/pull/472). Secure remote pairing and authorised host diagnostics remain tracked separately in [issue #470](https://github.com/lcswolf/orinoco-ai/issues/470). Consent-gated enhanced diagnostics remain in [issue #469](https://github.com/lcswolf/orinoco-ai/issues/469).

## Placement in Orinoco

Add a **Host Worker** group to the existing administrator-only System diagnostics / test area. Keep it alongside the existing Orinoco application diagnostics, but visually distinguish host-level observations from container-level metrics.

The panel must clearly label its target environment and show one of these states:

- **Not configured** — no worker endpoint/pairing has been configured.
- **Not paired** — configuration exists but authenticated pairing has not completed.
- **Connected** — authenticated worker status was received recently.
- **Stale** — the last authenticated heartbeat is older than the configured freshness threshold.
- **Unavailable** — a request failed or the worker is unreachable.
- **Unknown** — there is insufficient evidence to classify the state.

Never treat a saved configuration, successful previous request, or process existence as proof of current worker health.

## Initial read-only checks

Once secure pairing is implemented, expose only a fixed response schema containing:

- Worker protocol and installed version.
- Host operating-system identity and supported platform check.
- systemd oneshot service and timer state.
- Heartbeat observation time, age, owner and file-mode validation result.
- Last successful worker run and last failure category, where available.
- Advisory capacity snapshot with explicit limitations and observation timestamp.

Do not expose raw environment variables, command output, file paths beyond an approved display label, credentials, customer content or arbitrary log text. Host RAM, CPU and filesystem figures must be labelled advisory and must not be presented as Panel allocations, dedicated capacity or verified game-storage capacity.

## Test actions

Keep checks separated by risk:

1. **Refresh status** — fetch the latest bounded status snapshot.
2. **Run self-check** — non-mutating worker protocol, configuration and local prerequisites check.
3. **Failure/recovery acceptance** — a controlled, self-restoring test that may deliberately exercise the worker's recovery path. Permit only on a disposable staging host.
4. **Rollback/reinstall acceptance** — destructive to the worker installation; permit only on a disposable staging host and require a second explicit confirmation.

The UI must never provide a free-form command box, arbitrary path field, script upload, or generic remote terminal.

Every run should show queued/running/completed/failed state, start and completion timestamps, a stable test identifier, concise structured results, and a safe failure category. Repeated clicks must not create overlapping executions. Apply bounded timeouts and concurrency limits on the server as well as disabling duplicate UI submissions.

## Authorisation and execution boundary

- All routes are administrator-only and require the normal authenticated session and CSRF protection for state-changing requests.
- Pairing uses a dedicated least-privilege identity and authenticated protocol with replay protection and explicit host identity binding.
- The Orinoco web process must not run as root and must not receive general sudo or systemd access.
- A small privileged host-side component may expose only named, versioned, allowlisted operations. Validate every request against a strict schema and reject unknown fields and operation identifiers.
- Do not let the worker become a general command runner or file browser.
- Audit who initiated each test, target environment, test ID, outcome and timestamps. Do not record secrets or customer content.
- Keep the host-worker channel and the existing customer Pterodactyl Client API integration separate.
- Do not restart Wings, alter Panel allocations, power customer servers, retrieve customer logs or change customer data as part of this test centre.

## Evidence and privacy

Provide a downloadable, privacy-filtered evidence report containing only the approved structured fields above, software/protocol versions, timestamps, test IDs, outcomes and safe failure categories. Do not bundle raw host logs by default. Any future log collection must be a separate consent-gated workflow and must satisfy issue #469 before it can be enabled.

## Acceptance checklist

- [ ] Non-admin users cannot see, call or infer the existence of admin worker controls through API responses.
- [ ] Missing, invalid, expired and revoked pairing credentials fail closed.
- [ ] Missing, malformed, stale and future-dated heartbeat values render as unknown/stale rather than healthy.
- [ ] UI distinguishes configuration, connectivity, freshness and test outcome.
- [ ] Every endpoint validates strict request and response schemas.
- [ ] CSRF, audit, timeout, concurrency and duplicate-submission protections are tested.
- [ ] No arbitrary command, path, script or raw log retrieval is possible.
- [ ] Recovery and rollback actions are unavailable on production-labelled targets and require explicit disposable-host confirmation.
- [ ] Failure paths do not expose secrets, customer identifiers or raw exception details.
- [ ] Frontend tests cover loading, empty, stale, unavailable, malformed and completed states.
- [ ] Operator documentation explains setup, pairing, staging-only destructive tests and recovery.
- [ ] Exact-head CI passes and a disposable Ubuntu 24.04 VM reboot/timer acceptance is recorded before beta enablement.

## Delivery sequence

1. Merge and validate the isolated local worker foundation independently.
2. Implement secure pairing and a narrow authenticated read-only status protocol under #470.
3. Add the admin UI and read-only API integration under #473.
4. Add the self-check action and structured evidence report.
5. Add disposable-host recovery and rollback acceptance actions only after their host-side allowlists and environment guard are verified.
6. Update the release checklist only after exact-head CI and staging evidence exist.


## Managed installation workflow

Treat the Host Worker as a separately installed and versioned component. Do not bundle its privileged service, installer or lifecycle into the Orinoco web application container.

The administrator UI is the guided installer and acceptance-test entry point:

1. **Preflight:** check the target OS/version, architecture, required system facilities, available disk space and existing worker state. Show blockers before offering installation.
2. **Install package:** present a version-pinned, integrity-verified installer from the project release artifacts. The UI may offer a copyable command or downloadable script, but must show the exact target, version, permissions and changes first. Never fetch and execute an unpinned `latest` script.
3. **Privilege boundary:** installation requiring elevated privileges must be run by the administrator on the host through an explicit, visible action. Do not pass root credentials to Orinoco or execute the installer as the web process. The installer must be idempotent, narrowly scoped, and support a documented uninstall/rollback path.
4. **Pairing:** after installation, guide the administrator through short-lived, single-use pairing. Display only the minimum required pairing state; never expose reusable secrets in logs, browser storage or support bundles.
5. **Validation:** run the non-mutating self-check and verify the installed version, service/timer, heartbeat permissions and protocol compatibility. Show each result with timestamps and actionable explanations.
6. **Upgrade/recovery:** detect version drift and offer an explicit versioned upgrade or repair flow. Preserve configuration and evidence where safe; require confirmation for removal or destructive recovery. Never silently upgrade the host worker.
7. **Completion:** show a clear pass/fail summary and export a privacy-filtered test report. A failed or incomplete install must remain visibly unpaired/unavailable, not be reported as healthy.

The UI must distinguish **installer preparation**, **installation performed by the administrator**, **pairing**, and **post-install tests**. It must not imply it has installed anything until the host-side result has been authenticated and verified.

Keep install scripts and packages separate from application releases, with checksums/signatures, supported OS/architecture metadata, a version compatibility policy, and a documented rollback. Test installer success, interrupted install, rerun/idempotency, upgrade, uninstall/rollback, insufficient privileges, unsupported OS, tampered artifact and service/timer failure on disposable Ubuntu staging hosts before enabling the workflow in a beta.
