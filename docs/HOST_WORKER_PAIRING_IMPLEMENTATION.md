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
- PR #486 integrates host registration, lifecycle listing and revocation into
  the existing Admin → System diagnostics → Host Worker installation & fleet
  section. It deliberately does not display pairing tokens or offer pairing
  actions yet; the existing pinned-installer flow remains separately gated.
- The application-side host store deliberately does not mark a host paired or
  verified. It does not yet consume a worker CSR, issue certificates, or accept
  a heartbeat. A token issued by the admin endpoint is not proof of worker
  identity or connectivity.

## Not yet implemented

The application-side store and initial admin inventory/token endpoints are now
connected, but there is no worker transport or enrolment redemption endpoint.
The HTTP routes enforce the live administrator session and CSRF; the store
re-checks active administrator identity. The endpoints do not yet validate
CSRs, issue or rotate certificates, perform mutual TLS, check certificate
revocation, or dispatch host operations. Do not add CSR submission or report a
host as paired until those layers are implemented and reviewed.

The in-memory result of `validate_request_envelope` is not a replay guarantee.
A production dispatcher must call `claim_request` inside the authenticated
request path and must do so before any operation dispatch. If the claim fails,
the request must be rejected. The sequence and request-ID claim must not be
split into separate transactions.

## Required production integration

1. Extend the inventory panel into the guided install and Test Centre flow,
   including safe one-time token display and timestamped lifecycle results.
2. Atomic CSR submission that validates the worker-generated public key and
   binds it to the pending host and installation before consuming the token.
3. A reviewed certificate authority/key custody and worker-transport design,
   issuance, secure certificate delivery, rotation and revocation.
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


## Worker-local key preparation slice

The stacked implementation branch now adds `orinoco_host_worker.identity`:

- Generates an Ed25519 private key on the worker host and retains it at
  `/var/lib/orinoco-host-worker/worker-identity-ed25519.pem`.
- Requires the state directory to be absolute, real (no symlink), owned by
  the worker account and inaccessible to group/other users.
- Creates the private key with exclusive/no-follow file creation and mode
  `0600`; refuses symlinked, non-regular, wrongly owned, permissive or
  malformed existing key files.
- Derives a stable worker ID from the public-key fingerprint and builds a
  signed CSR with a URI SAN bound to that ID.
- Exposes the CSR through the local `--prepare-pairing` maintenance option.
  Only the public CSR is printed; the private key is never printed or returned.
- Installs the identity module and its separately hash-locked cryptography dependency as part of the standalone Host Worker package. The heartbeat runtime imports the identity module lazily, so normal local heartbeat operation does not depend on cryptography.

This is the first executable identity step, not a pairing implementation.
There is still no enrolment endpoint, CA signing, certificate delivery,
mutual TLS transport, staff authorisation or remote heartbeat. Do not mark a
worker Paired or Verified and do not expose the CSR submission over HTTP until
the server-side trust lifecycle is implemented and reviewed.
