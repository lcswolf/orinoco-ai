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
- PR #498 adds the standalone worker `--pair` command. It prompts for the
  one-time token interactively, submits the public CSR over verified HTTPS,
  pins the administrator-provided CA fingerprint, validates the returned
  certificate against the local private key and persists only public
  certificate material alongside the host-local private key.
- PR #505 adds a fixed-schema heartbeat ingress. It requires an exact trusted
  proxy peer, a Caddy mTLS-verified marker, the certificate fingerprint and
  worker URI SAN; the application independently matches the fingerprint to an
  active, unrevoked, unexpired certificate bound to the host and installation.
  Heartbeat sequence and request-ID replay claims are atomic. The heartbeat
  ledger is bounded to seven days, while the host's monotonic sequence remains
  the durable replay barrier.
- PR #500 adds an opt-in dedicated Caddy mTLS site example, browser-site header
  stripping, Nginx heartbeat rate limiting and an exact-IP trusted-proxy
  environment setting. The trusted-proxy setting is empty by default.
- A received heartbeat updates evidence timestamps but deliberately leaves the
  host Paired. Only successful Test Centre acceptance may mark it Verified.

- PR #506 adds the standalone worker mTLS heartbeat sender. The one-shot timer
  first writes the existing private local snapshot, then (only when a pairing
  bundle exists) sends a small fixed-schema heartbeat to the separately
  configured worker hostname using the local client certificate and private
  key. The server hostname is verified with the system TLS trust store; ambient
  HTTP proxy settings are bypassed. A private, locked, fsync-backed monotonic
  sequence file and random request IDs prevent local sequence rollback and
  request replay. Unpaired workers remain local-only.
- PR #506 requires the dedicated worker URL at explicit pairing time and stores
  it in the private pairing metadata. The periodic systemd service is permitted
  AF_INET/AF_INET6 solely because the authenticated HTTPS heartbeat now needs
  network access; it remains an unprivileged, hardened oneshot service.

## Not yet implemented

The one-time token/CSR enrolment endpoint now issues and persists a short-lived
client certificate and marks the host Paired only after the token is atomically
consumed and certificate metadata is committed. Host revocation invalidates
the certificate records. The server-side heartbeat ingress and Caddy mTLS configuration example now
exist, but there is not yet a live Caddy → Nginx → Orinoco mTLS acceptance test,
certificate rotation workflow, or Test Centre verification runner. The worker
sender is implemented in PR #506 but remains unverified against a real
end-to-end deployment. The exact trusted-proxy
IP must be measured and configured in the actual deployment; until then both
enrolment and heartbeat ingress fail closed. A Paired host is not Verified.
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

## Heartbeat ingress deployment notes

The worker endpoint is deliberately split from the ordinary browser/admin route:

- Set `ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS` only to the exact address observed as the immediate peer by the Orinoco app process. It is empty by default; do not guess a Docker/Pterodactyl bridge address.
- Set `ORINOCO_HOST_WORKER_DOMAIN` to a dedicated DNS hostname and `ORINOCO_HOST_WORKER_CA_CERT` to the host path of the public CA PEM exported from Orinoco. Never copy the CA private key to Caddy.
- Caddy terminates worker mTLS on that dedicated hostname and proxies only to Nginx loopback port 8082. Nginx port 8082 accepts only the heartbeat path and is not publicly bound.
- The ordinary Caddy browser/IP sites remove all three worker identity headers. The ordinary Nginx port 8081 returns 404 for the heartbeat path. This prevents the public browser site from spoofing Caddy's mTLS assertions.
- Keep ports 8081 and 8082 loopback-only and block direct access to the Orinoco Pterodactyl allocation. Measure the immediate peer inside the application container before setting the trusted proxy IP.
- Validate the Caddyfile and Nginx config before reload, then test a valid worker certificate, missing certificate, invalid CA, spoofed headers via the ordinary hostname, direct listener access, revoked certificate and stale/replayed sequence on a disposable node.

## Required production integration

1. Complete the independent review of CA key custody, encrypted backup,
   rotation and revocation. The current online local CA primitive is not
   production-approved.
2. Add the standalone worker's periodic, jittered mTLS heartbeat sender. It
   must persist a monotonic sequence safely, use the dedicated worker hostname,
   and send only the fixed bounded heartbeat schema.
3. Verify the Caddy → Nginx → Orinoco trust boundary end to end on a disposable
   Ubuntu 24.04 host, including spoofed headers on browser sites, untrusted
   peers, revoked/expired certificates and direct-allocation bypass attempts.
4. Add heartbeat freshness classification and a clear stale/unavailable state;
   receipt alone must not imply that every health check passed.
5. Finish the Orinoco-led guided install and Test Centre flow, including
   installer evidence, safe one-time token display, named tests and timestamped
   structured results in Orinoco's existing logging system.
6. Validate the exact request envelope and atomically claim its sequence/request
   ID before any future dispatch. Reject unknown operation IDs, arguments,
   identities and stale requests.
7. Keep the first operation allowlist read-only: `worker.status`,
   `host.facts`, `wings.status` (fixed `wings.service` only) and
   `worker.self_check`.
8. Keep arbitrary shell, user-controlled paths, units, URLs, scripts, file
   globs, customer-server actions and privileged service mutations prohibited.
9. Keep consent-gated diagnostics separate; heartbeat connectivity must not
   silently enable additional collection.
10. Complete disposable Ubuntu 24.04 install, reboot, heartbeat, revocation,
    recovery, rollback and permission-boundary acceptance before beta enablement.

Until these are complete, hosts may be paired in controlled testing but must not be marked Verified or enabled for production monitoring.
