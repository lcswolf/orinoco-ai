# Host Worker pairing protocol implementation notes

This document records the boundary between the protocol primitives and a production
pairing service. The current code is intentionally not a remote pairing endpoint.

The Host Worker is an independently versioned and released component. Its privileged
installation remains an explicit administrator-run host operation; the Orinoco web
process does not receive root credentials or execute host installation commands.
These protocol primitives are library/state foundations and do not alter that release
or installation boundary.

## Implemented primitives

- `orinoco_host_worker.protocol` creates 256-bit one-time enrolment tokens and
  SHA-256 verifiers, validates immutable worker/installation/tenant/host bindings,
  and strictly validates bounded read-only request envelopes.
- `orinoco_host_worker.pairing_store.SQLitePairingStore` is a standalone
  worker-package SQLite primitive for atomic token-verifier and replay claims.
  It is not the Orinoco control-plane database and is not yet called by a
  network listener.
- PR #486 adds `orinoco.host_worker.store` to the Orinoco application database:
  a stable installation identifier, customer-account-bound host inventory,
  one-time enrolment-token hashes, replacement/revocation, active-admin checks
  and append-only content-free lifecycle events.
- PR #486 also adds admin-only, CSRF-protected inventory create/list/revoke
  endpoints and a one-time pairing-token endpoint. The token response is
  marked `no-store`/private and `no-referrer`; only the hash is persisted.
- PR #485 restores worker-local Ed25519 identity preparation in
  `orinoco_host_worker.identity`: a stable public-key-derived worker ID,
  owner-only private-key storage, and a signed CSR. The standalone package
  includes a separate hash-locked cryptography dependency file, and the
  explicit `--prepare-pairing` operation prints only the public CSR.
- PR #494 adds strict Orinoco-side validation for worker-generated Ed25519
  CSRs: signature verification, public-key-derived worker ID, exact subject,
  exact single URI SAN and rejection of extra extensions or concatenated PEM.
- PR #495 adds an explicit Admin UI action to initialize a local Host Worker
  certificate authority, read its state and export only its public certificate.
  The CA private key is stored in a private Orinoco data directory with mode
  0600; GET/status operations never create it. A constrained short-lived
  client-certificate issuer signs only a CSR that passes the validator.
- PR #486 integrates host registration, lifecycle listing and revocation into
  the existing Admin → System diagnostics → Host Worker installation & fleet
  section. It deliberately does not display pairing tokens or offer pairing
  actions yet; the existing pinned-installer flow remains separately gated.
- The application-side host store deliberately does not mark a host paired or
  verified. It does not yet consume a worker CSR, issue certificates, or accept
  a heartbeat. A token issued by the admin endpoint is not proof of worker
  identity or connectivity.

## Not yet implemented

The application-side store, inventory/token endpoints, CSR validator and CA
signing primitive now exist, but they are not yet connected into a complete
pairing flow. There is no CSR submission/token redemption endpoint, no atomic
consumption-and-certificate-persistence transaction, no certificate delivery
to the worker, no mTLS transport, no certificate rotation/revocation registry,
and no authenticated heartbeat ingestion. The CA is currently an online local
signing key protected by filesystem ownership and mode 0600; it requires
independent security review before production use. An offline root/online
intermediate split or isolated signer may be required. Do not report a host as
paired or verified until the full trust lifecycle and authenticated heartbeat
are complete.

The in-memory result of `validate_request_envelope` is not a replay guarantee.
A production dispatcher must call `claim_request` inside the authenticated
request path and must do so before any operation dispatch. If the claim fails,
the request must be rejected. The sequence and request-ID claim must not be
split into separate transactions.

## Required production integration

1. Finish the Orinoco-led guided install and Test Centre flow, including
   installer evidence, safe one-time token display, named tests and timestamped
   structured results in Orinoco's existing logging system.
2. Add an atomic CSR submission/redemption endpoint that validates the worker
   public key, binds it to the pending host and installation, consumes the
   one-time token exactly once, issues a client certificate and persists its
   serial/fingerprint before returning the certificate chain.
3. Complete the independent review of CA key custody, encrypted backup,
   rotation and revocation. The current online local CA primitive is not
   production-approved.
4. Implement mutual TLS on a dedicated worker endpoint with strict client
   identity binding, proxy-header trust boundaries and fail-closed behaviour.
5. Add authenticated, jittered, bounded heartbeat ingestion and freshness
   tracking. Heartbeat receipt alone must not imply that every health check passed.
6. Validate the exact envelope and atomically claim its sequence/request ID
   before dispatch. Reject unknown operation IDs, arguments, identities and
   stale requests.
7. Keep the first operation allowlist read-only: `worker.status`,
   `host.facts`, `wings.status` (fixed `wings.service` only) and
   `worker.self_check`.
8. No arbitrary shell, user-controlled paths, units, URLs, scripts, file globs,
   customer-server actions, or privileged service mutations.
9. Consent-gated diagnostics remain a separate feature and are not enabled by
   pairing or heartbeat connectivity.
10. Disposable Ubuntu 24.04 tests for concurrent enrolment, replay, certificate
    expiry/revocation, reboot heartbeat, recovery, rollback, permission
    boundaries and failure modes before enabling beta pairing.

Until these are complete, the Host Worker remains local-only and unpaired.
