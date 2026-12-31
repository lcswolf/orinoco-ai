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