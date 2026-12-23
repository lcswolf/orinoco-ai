# Host Worker Pairing and Authorised Diagnostics Protocol

**Status:** Proposed protocol contract for issue #470. This is not an implementation or a claim that remote pairing is available. The current Host Worker remains local-only and unpaired.

## Security goals and non-goals

Connect one separately installed Host Worker to one Orinoco installation. Authenticate both ends, bind worker identity to an explicitly approved host record, and permit only fixed, read-only operations.

No remote shell, command runner, file browser, arbitrary path access, customer-server control, Wings restart, Panel allocation changes, or general-purpose plugin execution. AI-generated text is never an executable instruction.

## Trust boundaries

- The Orinoco application container receives no root access, worker private key, or Docker socket access.
- The worker runs under its dedicated unprivileged system account. Installation and upgrades remain administrator-run, integrity-verified operations; the runtime worker cannot self-upgrade.
- Orinoco stores public identity/certificate metadata and revocation state. Private keys are generated and retained on the worker and never uploaded.
- Staff identity and authorisation are checked by Orinoco for every operation. Pairing does not grant staff permissions.
- A worker is bound to one tenant and one immutable host record. Reassignment requires explicit revocation and new enrolment.

## Cryptographic profile

Use TLS 1.3 with mutual TLS for every worker connection. The worker generates a unique private key locally using an OS cryptographic random source; private key material must be owner-only and never logged or included in support bundles. Use a well-supported TLS library and certificate store, not custom cryptography.

Orinoco issues a short-lived client certificate only after successful one-time enrolment and administrator approval. Authenticated identity claims bind the certificate to a stable worker ID, Orinoco installation ID and host-record ID. The server validates chain, validity, client-auth usage, installation binding, worker status and revocation state on every connection. The worker validates the Orinoco server certificate and configured server name. No insecure TLS mode or verification bypass is permitted.

Target certificate validity is 30 days. Renewal uses the existing authenticated identity and cannot silently change tenant or host binding. Rotation supports a bounded 24-hour overlap where both old and new credentials are accepted; the old credential is then revoked. Emergency revocation takes effect immediately at the server and causes the worker to stop accepting work when it next reconnects. Revocation is checked online, not inferred solely from expiry.

## One-time enrolment

1. An authenticated administrator creates a pending host record and explicitly starts pairing in the admin UI.
2. Orinoco creates a cryptographically random, single-use enrolment secret with at least 256 bits of entropy. Store only a verifier/hash. Bind it to the installation, tenant, host record, intended protocol version and expiry (target 10 minutes).
3. Display the secret once. Never write it to logs, analytics, browser telemetry, support bundles or audit payloads. Supply it to the worker through the documented local installation flow; never put it in a URL, command-line argument, shell history or process listing.
4. The worker generates its key locally and submits the enrolment secret, public key, protocol version and a fresh client nonce over validated server TLS.
5. The server atomically consumes the secret, validates expiry, binding, protocol compatibility and nonce, then returns a short-lived certificate and server trust information. Concurrent or replayed use fails. The response is bound to the submitted public key.
6. The worker verifies that the certificate matches its local key and expected installation/host identity, stores it with restrictive permissions, and performs an authenticated read-only self-check.
7. Orinoco changes state to paired only after the authenticated self-check succeeds. It changes state to verified only after required health observations are fresh and valid. Token submission alone is not proof of pairing.

Failed enrolment must not reveal whether a token exists or is merely expired. Rate-limit attempts by source and pending host, apply bounded backoff, and emit a redacted audit event. A consumed, expired, revoked or mismatched token can never be reused.

## Request authentication and replay protection

TLS protects transport, but application-level duplicate and stale execution must also be prevented:

- Every request has protocol version, worker ID, request ID (128-bit random), monotonically increasing per-worker sequence, issue time, expiry, operation ID and strict typed arguments.
- Accept only a small clock-skew window (target 60 seconds) and short request lifetime (target 30 seconds).
- Enforce a unique worker/request-ID pair and monotonic sequence in durable storage. A duplicate returns the previously recorded result where safe; it never executes again.
- Reject sequence rollback, expired requests, unknown protocol versions, unknown operations, malformed schemas, oversized payloads and identity/host mismatches.
- Responses include request ID, worker ID, operation ID, completion time and bounded structured result. Reject uncorrelated responses.
- Authorise against current staff permissions and host scope at dispatch, and again at result retrieval if the staff session or authorisation has changed.

## Initial operation allowlist

The first remote protocol release may expose only these fixed operations:

| Operation ID | Purpose | Limits |
|---|---|---|
| worker.status | Worker version, protocol version, service/timer state and heartbeat metadata | Fixed schema; no arbitrary unit names |
| host.facts | Supported OS/architecture and bounded CPU, memory and root-filesystem facts | No process listing, environment, command output or customer data |
| wings.status | Read the fixed wings.service state | Enumerated state only; no restart/stop/start |
| worker.self_check | Validate worker-owned files, permissions and local service configuration | Read-only; no repair or mutation |

Unknown operations are denied by default. Do not accept caller-supplied command names, paths, systemd unit names, URLs, regular expressions, file globs, shell text or arbitrary filters. Each adapter has a fixed schema, response size limit, timeout and rate limit. The web process cannot call systemd or subprocess APIs directly.

Diagnostic retrieval is not included in this first protocol slice. A later separately reviewed extension must define exact log sources, byte/time limits, redaction before transmission, owner consent and staff authorisation, seven-day maximum default retention, storage caps and expiry. Raw customer content and game-server console logs remain excluded unless a separate consent-gated design explicitly approves a narrowly scoped source.

## Heartbeats, retries and availability

Workers send a small authenticated heartbeat on a jittered schedule. The server records observed_at, received_at, worker identity, protocol version and per-check freshness separately. A heartbeat proves connectivity, not that every check passed.

Use bounded exponential backoff with jitter, a maximum retry budget and no overlapping jobs. Requests must be idempotent or protected by durable request IDs. Stale, unavailable, unknown, degraded and healthy states remain distinct. Missing heartbeat is never healthy. Offline workers receive no queued privileged work; the first protocol queues no remote mutation actions.

## Audit and privacy

Every pairing, renewal, revocation, request, denial, timeout and result records verified staff identity or authenticated worker identity, tenant and host-record IDs, operation ID and protocol version, request ID and sequence, timestamps, outcome and bounded failure category.

Never record enrolment secrets, private keys, certificate private material, bearer credentials, raw diagnostic payloads or customer content. Audit records must be append-only to ordinary application roles and access-controlled. UI logs are redacted and bounded.

## Failure behaviour

- Invalid server certificate, revoked identity, tenant/host mismatch or protocol downgrade: fail closed; do not send host facts.
- Expired/invalid pairing token or replay: reject, rate-limit and audit without disclosing token state.
- Unknown operation or extra schema fields: reject; never best-effort interpret.
- Timeout, lost connectivity or malformed response: mark the relevant observation unavailable/unknown or stale; do not infer success.
- Rotation failure: retain the currently valid identity until expiry or explicit revocation; never overwrite the only working key before replacement verification.
- Orinoco database unavailable: worker performs no queued operation and does not weaken authentication or cache authorisation indefinitely.

## Acceptance matrix

Before enabling pairing outside development, test on disposable Ubuntu 24.04 VMs and a staging Orinoco instance:

- Single-use token success, expiry, wrong tenant/host, wrong protocol, concurrent redemption and replay.
- Key never leaves worker; file ownership/mode and backup/support-bundle exclusion.
- Mutual TLS validation, wrong server name, invalid chain, expired certificate and revoked certificate.
- Certificate renewal, overlap rotation, old-key revocation and interrupted rotation recovery.
- Duplicate request ID, sequence rollback, stale timestamp, expired request and duplicate delivery.
- Unknown operation, unknown fields, oversized payload, path/unit injection attempts and malformed response.
- Staff permission removal, tenant/host scope mismatch and non-admin denial.
- Worker/server restart, clock skew, DNS/network loss, retry exhaustion, recovery and no overlapping jobs.
- Rate limits, bounded resource use, audit completeness and secret redaction.
- Confirmation that no endpoint can invoke a shell, arbitrary subprocess, arbitrary file read, service mutation or customer-server action.

## Delivery stages

1. Protocol contract: review identity, trust, replay, allowlist and failure semantics.
2. Pure protocol primitives: schema validation, token verifier, request envelope validation and replay-store tests; no network listener or host actions.
3. Pairing service: short-lived enrolment and certificate issuance behind admin authorisation, with security tests.
4. Worker mTLS client: authenticated heartbeat and read-only status operations only.
5. Admin UI integration: accurate not-configured/not-paired/connected/stale/unavailable/unknown/verified states and audit trail.
6. Disposable-host acceptance: full matrix above. Only then consider a beta feature flag; diagnostics retrieval remains a separate approval.

No stage grants arbitrary command execution or service restart capability.
