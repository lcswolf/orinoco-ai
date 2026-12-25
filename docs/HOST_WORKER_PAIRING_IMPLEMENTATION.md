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
  and append-only content-free lifecycle events. Token plaintext is returned
  only by the explicit token-issue function and is never stored.
- The application-side host store deliberately does not mark a host paired or
  verified. It does not yet consume a worker CSR, issue certificates, or accept
  a heartbeat. A token issued by the storage primitive is not proof of worker
  identity or connectivity.

## Not yet implemented

The new application-side store is not yet called by an admin endpoint or worker
transport. Its storage methods check active administrator IDs, but an HTTP route
must still enforce the live session, CSRF and request-scope boundary. The
primitives do not yet validate CSRs, issue or rotate certificates, perform mutual
TLS, check certificate revocation, or dispatch host operations. Do not expose
token issuance or enrolment redemption over HTTP until those layers are
implemented and reviewed.

The in-memory result of `validate_request_envelope` is not a replay guarantee.
A production dispatcher must call `claim_request` inside the authenticated
request path and must do so before any operation dispatch. If the claim fails,
the request must be rejected. The sequence and request-ID claim must not be
split into separate transactions.

## Required production integration

1. Admin-authenticated, CSRF-protected HTTP routes and UI for explicit tenant
   and host scope, with safe one-time token display and lifecycle audit.
2. Atomic CSR submission that validates the worker-generated public key and
   binds it to the pending host and installation before consuming the token.
3. A reviewed certificate authority/key custody design, issuance, secure
   certificate delivery, rotation and revocation.
4. Mutual TLS with strict client identity binding and fail-closed behaviour.
5. Validate the exact envelope and atomically claim its sequence/request ID
   before dispatch. Reject unknown operation IDs, arguments, identities and
   stale requests.
6. Keep the first operation allowlist read-only: `worker.status`,
   `host.facts`, `wings.status` (fixed `wings.service` only) and
   `worker.self_check`.
7. No arbitrary shell, user-controlled paths, units, URLs, scripts, file globs,
   customer-server actions, or privileged service mutations.
8. Authenticated, jittered, bounded heartbeats with explicit stale/unavailable
   states; heartbeat receipt alone must not imply that every health check passed.
9. Consent-gated diagnostics remain a separate feature and are not enabled by
   pairing or heartbeat connectivity.
10. Disposable Ubuntu 24.04 tests for concurrent enrolment, replay, certificate
    expiry/revocation, restart recovery, rollback, permission boundaries and
    failure modes before enabling beta pairing.

Until these are complete, the Host Worker remains local-only and unpaired.
