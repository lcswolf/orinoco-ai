# Host Worker pairing protocol implementation notes

This document records the boundary between the implemented one-time enrolment
flow and the remaining production worker transport and monitoring service.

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
- PR #498 adds the standalone worker `--pair` operation. It prompts for the
  one-time token without echo or command-line exposure, submits the worker-owned
  CSR over HTTPS with redirects disabled, pins the administrator-visible CA
  SHA-256 fingerprint, verifies the returned client certificate against the
  local private key and CA, and atomically stores the public certificate chain
  and pairing metadata in a private worker-state bundle. The private key never
  leaves the host; the token is never written to disk.
- PR #496 adds a public one-time enrolment endpoint. It validates the token
  against the pending host and current Orinoco installation, validates the CSR,
  signs a client certificate, then atomically consumes the token, binds the
  worker identity and stores the certificate serial/fingerprint before
  returning the public certificate chain. Concurrent redemption attempts fail
  closed; host revocation revokes all issued certificates.
- PR #486 integrates host registration, lifecycle listing and revocation into
  the existing Admin → System diagnostics → Host Worker installation & fleet
  section. It deliberately does not display pairing tokens or offer pairing
  actions yet; the existing pinned-installer flow remains separately gated.
- PR #496 marks a host Paired only after a valid CSR has been signed and
  certificate metadata has been committed in the same transaction that
  consumes the one-time token. This still does not prove the worker has received
  or installed the certificate; Verified remains unavailable until an
  authenticated fresh heartbeat is received.

## Not yet implemented

The one-time token/CSR enrolment endpoint now issues and persists a short-lived
client certificate and marks the host Paired only after the token is atomically
consumed and certificate metadata is committed. The worker CLI can submit its
CSR and store the returned public certificate chain using the private key that
never leaves the host. Same-token/same-CSR retries return the exact certificate
for up to 24 hours if the network response is lost. Host revocation invalidates
the certificate records. However, there is not yet an mTLS heartbeat transport,
certificate revocation checking on incoming requests, or authenticated
heartbeat ingestion. A Paired host is not Verified.
The CA is currently an online local signing key protected by filesystem
ownership and mode 0600; it requires independent security review before
production use. An offline root/online intermediate split or isolated signer
may be required. Do not report a host as Verified until authenticated fresh
heartbeat evidence is received.

The in-memory result of `validate_request_envelope` is not a replay guarantee.
A production dispatcher must call `claim_request` inside the authenticated
request path and must do so before any operation dispatch. If the claim fails,
the request must be rejected. The sequence and request-ID claim must not be
split into separate transactions.

## Required production integration

1. Finish the Orinoco-led guided install and Test Centre flow, including
   installer evidence, safe one-time token display, named tests and timestamped
   structured results in Orinoco's existing logging system.
2. Add the worker-side pairing command that generates/retains the Ed25519 key,
   submits its CSR over HTTPS, and stores the returned certificate chain in the
   worker-private state directory without ever exporting the private key.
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
8. Build the Orinoco Test Centre workflow around those allowlisted checks,
   recording structured evidence, timestamps, correlation IDs and failures in
   the existing logging system. Keep destructive/recovery acceptance restricted
   to disposable staging hosts.
9. No arbitrary shell, user-controlled paths, units, URLs, scripts, file globs,
   customer-server actions, or privileged service mutations.
10. Consent-gated diagnostics remain separate and are not enabled by pairing or
    heartbeat connectivity.
11. Disposable Ubuntu 24.04 install, reboot, heartbeat, revocation, recovery,
    rollback and permission-boundary tests before beta enablement.

Until these are complete, the Host Worker remains local-only and unpaired.
