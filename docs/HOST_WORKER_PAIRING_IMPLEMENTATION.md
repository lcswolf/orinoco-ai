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
- `orinoco_host_worker.pairing_store.SQLitePairingStore` persists enrolment
  verifiers and replay state using SQLite transactions started with
  `BEGIN IMMEDIATE`.
- A token is bound to one worker, installation, tenant, host, protocol version
  and expiry. Consumption is a conditional update in the same transaction; a
  second concurrent consumer must fail.
- Request claims require the next sequence for that worker and a unique request
  identifier. The sequence update and request-ID insert are committed together.
  Concurrent claims cannot both reserve the same sequence.
- The store rejects symlink database paths and symlink parent directories,
  requires the immediate database directory to have no group/other permission
  bits, and sets the database file mode to owner read/write. Production must
  provision this directory under a root-owned, service-private location.
  SQLite journal files inherit the protection of that directory.

## Not yet implemented

The primitives are not yet called by an admin endpoint or worker transport.
They do not establish staff identity or permission, issue or rotate certificates,
perform mutual TLS, check certificate revocation, or dispatch host operations.
Do not expose these functions over HTTP until those layers are implemented and
reviewed.

The in-memory result of `validate_request_envelope` is not a replay guarantee.
A production dispatcher must call `claim_request` inside the authenticated
request path and must do so before any operation dispatch. If the claim fails,
the request must be rejected. The sequence and request-ID claim must not be
split into separate transactions.

## Required production integration

1. Admin-authenticated, CSRF-protected pairing request with explicit tenant and
   host scope and an audit event.
2. Cryptographically random, short-lived, single-use enrolment token; store only
   its verifier and consume it atomically.
3. Worker-generated private key that never leaves the worker; certificate
   signing only after successful token consumption and identity checks.
4. Mutual TLS with strict client identity binding, certificate expiry, rotation,
   revocation and fail-closed behaviour.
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
