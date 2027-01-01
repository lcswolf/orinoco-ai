# 2027-01-01 — Mainline integration rebuild

- Rebased the 68-file Host Worker implementation slice onto current main in `feat/host-worker-mainline-integration`.
- Mainline changes retained: diagnostic evidence schema, backup alert component and support-knowledge timing panel.
- Database schema advanced to v39 to include both mainline diagnostic evidence and Host Worker certificate-renewal/Test Centre records.
- Prior PR #520 exact-head automated evidence remains historical only; this new integrated head requires fresh CI. No live disposable-host/Game Panel acceptance is claimed by this port.

# Host Worker acceptance log

This is the chronological evidence log for Host Worker installation and integration acceptance. Keep it factual: a green CI run is not a live-host acceptance result, and an implementation milestone is not a release approval.

## 2026-12-31 — PR #520 exact-head automated acceptance

- Repository: `lcswolf/orinoco-ai`
- Pull request: [#520 — secure pairing, mTLS heartbeat and Test Centre](https://github.com/lcswolf/orinoco-ai/pull/520)
- Branch: `feat/host-worker-current-main-rebuild`
- Tested commit: `3f63abd33e1a6ad784018ecf7ee863b669afb6eb`
- Worker package version: `0.3.0`
- Signer package version: `0.1.0`
- Environment: GitHub-hosted CI; Ubuntu 24.04 workflow
- Overall result: automated checks passed; live disposable-host acceptance remains outstanding.

### Exact-commit workflow evidence

| Workflow | Run | Result |
| --- | ---: | --- |
| Tests | [#4282](https://github.com/lcswolf/orinoco-ai/actions/runs/52849859043) | Passed |
| Container build | [#3321](https://github.com/lcswolf/orinoco-ai/actions/runs/52849859196) | Passed |
| Host Worker independent release | [#244](https://github.com/lcswolf/orinoco-ai/actions/runs/52849859063) | Passed |
| Host Worker signer independent release | [#27](https://github.com/lcswolf/orinoco-ai/actions/runs/52849859232) | Passed |

The Tests workflow completed dependency lock compilation, dependency installation and audits, frontend syntax validation, Python/script compilation, independent signer wheel build/inspection and the test suite.

The Ubuntu 24.04 Host Worker workflow completed the automated install, service/timer checks, deliberate failure/recovery, uninstall/rollback, reinstall and final uninstall sequence. It also checked private heartbeat-state preservation and service-account removal.

### What this evidence proves

- The exact commit passed the listed automated workflows.
- The independent worker and signer packages can be assembled by their release workflows.
- The automated Ubuntu 24.04 installer/recovery path passed in CI.
- The current implementation includes the Host Worker 0.3.0 lifecycle, pairing, heartbeat and Test Centre code.

### What this evidence does not prove

- No public immutable release archive has been approved or pinned for production installer bootstrap.
- No live disposable VM has completed signer provisioning, measured socket UID/GID and peer-credential checks, pairing, mTLS heartbeat, renewal, reboot acceptance, restore or rollback.
- TLS-handshake enforcement of the current signed CRL, including stale/unavailable CRL fail-closed behaviour, is not yet accepted.
- Intermediate rotation overlap is not yet accepted.
- Docker Compose and Pterodactyl/Wings socket mappings have not both been measured and accepted.
- No production host has been enrolled or changed.

### Outstanding gates

1. Select and implement a maintained TLS ingress design that enforces worker-certificate revocation at the handshake and rejects missing, stale or unavailable CRL state.
2. Prove the Caddy-to-Nginx (or replacement ingress) authentication boundary and reject direct unauthenticated loopback access.
3. Measure the actual Orinoco host-visible UID/GID and Unix peer credentials on a disposable Compose host; repeat independently for Pterodactyl/Wings.
4. Complete intermediate rotation and overlap tests.
5. Publish exact worker and signer release archives, verify GitHub artifact and package SHA-256 digests, and pin immutable digests in the application manifests before enabling installer preparation.
6. Complete the full disposable Ubuntu 24.04 sequence: signer provision → worker install → pair → heartbeat → renewal → reboot → recovery → signer restore/activation → rollback.
7. Re-run all exact-head CI and security checks after the final changes.

## Recording future acceptance runs

Append a dated section for each run. Include:

- PR/commit SHA and component versions;
- environment type and OS version (never identify a customer production host);
- workflow/run URLs or disposable-VM test reference;
- package SHA-256 digests;
- test case, start/end timestamps and outcome;
- stable run/correlation IDs and redacted evidence-report reference;
- failures, recovery action and retest result;
- operator approval state and remaining gates.

Never include pairing tokens, private keys, passphrases, raw customer logs, full certificates containing private material, or other credentials. Keep detailed diagnostic collection separate and owner-authorised.

## 2026-12-31 — reconciled PR head automated checks

- Tested commit: `ca96275c3a6518e32632b7dfd12f18eeaa19232e`
- Pull request head: `feat/host-worker-current-main-rebuild`
- Environment: GitHub Actions, pull-request event
- Overall result: all four exact-head workflows passed. This is automated CI evidence, not live-host acceptance.

| Workflow | Run | Result |
| --- | ---: | --- |
| Tests | [#4315](https://github.com/lcswolf/orinoco-ai/actions/runs/52957661865) | Passed |
| Container build | [#3350](https://github.com/lcswolf/orinoco-ai/actions/runs/52957661738) | Passed |
| Host Worker independent release | [#245](https://github.com/lcswolf/orinoco-ai/actions/runs/52957661778) | Passed |
| Host Worker signer independent release | [#28](https://github.com/lcswolf/orinoco-ai/actions/runs/52957661724) | Passed |

This head also includes the acceptance-log index, reconciled CA custody documentation and preservation of the `backup` alert component in the current database alert allowlist.

### TLS-handshake CRL enforcement investigation

The current Caddyfile uses Caddy's standard `client_auth` CA trust-pool configuration. Caddy's standard distribution documents configurable client-certificate verifier modules, but the standard bundled verifier is the leaf allowlist; CRL revocation is not supplied by the current configuration. Orinoco separately checks the signer's signed CRL in the application heartbeat and renewal handlers. That application-layer check is not TLS-handshake rejection and must not be described as such.

A candidate integration exists: `github.com/gr33nbl00d/caddy-revocation-validator`, which provides a non-standard Caddy verifier with CRL support (latest inspected tagged module: v1.1.0). It is not yet adopted. Before choosing it, the project must pin the exact Caddy and module versions, review its source and licence, build a reproducible Caddy binary, configure strict signed-CRL validation with fail-closed freshness semantics, define how the signer publishes the current CRL to the ingress without exposing signer private state, and test revocation plus stale/missing-CRL behaviour at the actual TLS handshake. Do not add a verifier directive to a stock Caddy image: it will not have the module and configuration validation will fail.

References:
- Caddy TLS client-auth documentation: https://caddyserver.com/docs/caddyfile/directives/tls
- Candidate verifier source and configuration: https://github.com/Gr33nbl00d/caddy-revocation-validator
- Candidate tagged module metadata: https://pkg.go.dev/github.com/gr33nbl00d/caddy-revocation-validator

This investigation narrows the implementation choice but does not close the revocation gate.

The v1.1.0 source review confirms that predefined CRL URLs can be configured with `predefined_crl_strict`; the module denies client handshakes while the configured CRL is not loaded or has expired. Keep this explicitly set to `true`, rather than relying on an implicit default. The module retries unavailable CRL sources and can retain a previously loaded CRL while it remains within its validity window.

The signer currently issues CRLs with a 24-hour `nextUpdate`. That validity window is too long for the intended short revocation-detection window if the ingress loses contact with the signer after caching a CRL. The implementation therefore also needs a deliberately short CRL validity period and a shorter ingress refresh interval, with tests proving the exact maximum revocation propagation delay and fail-closed behaviour after expiry. A revocation should produce a new CRL number immediately; Caddy must observe it promptly. The signer state directory is private (mode 0700), so Caddy must receive only the public signed CRL through a separately designed read-only publication path; it must never mount or read signer state or keys.

The candidate v1.1.0 module declares Caddy v2.11.9 and Go 1.26.0 in its module requirements. Pin and build against those exact compatible versions (or a separately tested later pair), rather than building against floating `latest` tags.
