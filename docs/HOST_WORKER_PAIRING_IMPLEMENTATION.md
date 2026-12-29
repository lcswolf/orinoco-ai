# Host Worker pairing protocol implementation notes

This document separates the implemented Host Worker protocol and application
flows from the deployment acceptance and production-hardening work that remains.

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
- Host Worker certificate issuance now delegates through
  `orinoco.host_worker_signer_client` to the separately versioned signer
  component. The Orinoco web process has no local CA key creation, loading or
  signing path. Admin status is read-only and exposes only the offline root
  public certificate and SHA-256 fingerprint. The legacy initialize endpoint
  returns HTTP 410 and cannot create key material.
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
- PR #500 adds a fixed-schema heartbeat ingress. It requires an exact trusted
  proxy peer, a Caddy mTLS-verified marker, the certificate fingerprint and
  worker URI SAN; the application independently matches the fingerprint to an
  active, unrevoked, unexpired certificate bound to the host and installation.
  Heartbeat sequence and request-ID replay claims are atomic. The heartbeat
  ledger is bounded to seven days, while the host's monotonic sequence remains
  the durable replay barrier.
- PR #500 adds an opt-in dedicated Caddy mTLS site example, browser-site header
  stripping, a separate loopback-only Nginx listener on 8082 for heartbeat
  traffic, and an exact-IP trusted-proxy environment setting. The ordinary
  browser listener on 8081 returns 404 for heartbeat requests. The
  trusted-proxy setting is empty by default.
- PR #503 adds the first evidence-based Test Centre verification run. It
  evaluates the latest authenticated heartbeat, current certificate and
  installation binding, owner state, heartbeat freshness/sequence, worker
  version, service/timer state, self-check and clock skew. It records a
  correlated, timestamped check list. Only an explicit successful Test Centre
  run changes Paired to Verified; a failed run leaves the host Paired (or
  preserves Pending/Revoked). This is an evidence evaluation, not a remote
  command runner.
- PR #501 adds the standalone worker's mTLS heartbeat sender. It loads the
  host-local private key and certificate bundle, validates the certificate
  chain again before use, verifies the public server certificate through the
  normal system trust store, and sends only the fixed heartbeat schema to a
  separate worker-only HTTPS hostname. A file-locked, owner-only sequence
  counter is atomically advanced before every send, so failed sends never
  reuse a sequence. The systemd unit allows only the outbound address families
  needed for HTTPS; the worker remains unprivileged.
- A received heartbeat updates evidence timestamps but deliberately leaves the
  host Paired. Only successful Test Centre acceptance may mark it Verified.
  Verified hosts continue to send authenticated heartbeats; heartbeat receipt
  must not demote them back to Paired.

## Disposable VM reboot acceptance

Host records are production-safe by default. An administrator must explicitly
mark a record as a **Disposable test VM** when registering it before the reboot
acceptance controls appear. This designation is not inferred from its name or
customer account.

Host Worker 0.3.0 reports only the kernel boot UUID alongside its bounded
health heartbeat. The server accepts legacy heartbeats without that optional
field so older installations remain Paired, but they cannot pass current
Test Centre verification or start reboot acceptance. Test Centre records the
current boot UUID and sequence as a baseline,
then instructs the administrator to reboot the disposable VM manually through
the provider or host console. Orinoco never issues a reboot, shell command,
service restart or other remote host action. After the worker timer returns,
Test Centre checks that a newer heartbeat has a different boot UUID and that
the worker service, timer and self-check are healthy. The result is timestamped
and appended to the host event history. A reboot test does not itself mark a
host Verified; the ordinary Test Centre verification remains separate.

## Pairing and heartbeat execution boundary

The worker service runs as the dedicated unprivileged `orinoco-worker` account.
The administrator-run pairing command must therefore also run as that account,
so the private key, pairing bundle and heartbeat sequence state are owned by
the service identity. Do not pair as root and then leave root-owned state that
the worker cannot read.

When uninstalling, the worker service account is removed if no worker identity
exists. If a prepared/paired identity is retained, the locked no-login account
is retained as its owner too; removing it would orphan the private key and
break a safe reinstall. The explicit `--purge-state` operation removes both
the identity state and that account.

The guided Admin UI should generate the exact command with:
- the ordinary Orinoco HTTPS origin for one-time enrolment;
- the separately configured worker-only HTTPS hostname for mTLS heartbeats;
- the public CA SHA-256 fingerprint shown by Orinoco;
- the administrator-run interactive token prompt (never a token in argv).

If no worker-only heartbeat URL is supplied, pairing remains local-only and
the timer does not attempt network delivery. The periodic service runs as
`orinoco-worker`, uses the fixed 90-second timer plus systemd jitter, and
sends only the bounded health fields. It does not upload the local host
inventory snapshot.


## Authenticate the local Caddy → Nginx hop

The worker-facing Nginx listener is loopback-only, but loopback is not an
authentication boundary: another local process could otherwise connect to
port 8082 and forge the headers that assert Caddy verified the worker
certificate. The listener therefore requires a separate Caddy client
certificate. This local proxy identity is independent of the Host Worker CA
and must never be reused as a worker certificate.

Provision the local proxy CA and its two leaf certificates once on the proxy
host. This is an explicit host-administrator operation; do not run it from the
Orinoco container or web UI. The example below requires the Caddy service
account/group to exist and stores only the Caddy client key as group-readable
by Caddy. Nginx's master process reads its server key as root.

```sh
sudo bash <<'EOF'
set -Eeuo pipefail
command -v openssl >/dev/null
getent group caddy >/dev/null || { echo "Caddy service group is missing" >&2; exit 1; }
id caddy >/dev/null 2>&1 || { echo "Caddy service account is missing" >&2; exit 1; }

d=/etc/orinoco-host-worker-proxy
install -d -o root -g caddy -m 0750 "$d"
umask 077

openssl genpkey -algorithm ED25519 -out "$d/ca.key"
openssl req -x509 -new -key "$d/ca.key" -out "$d/ca.crt" -days 3650 \
  -subj "/CN=Orinoco Host Worker Proxy CA" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"

openssl genpkey -algorithm ED25519 -out "$d/server.key"
openssl req -new -key "$d/server.key" -out "$d/server.csr" \
  -subj "/CN=orinoco-host-worker-proxy.internal"
cat > "$d/server.ext" <<'EXT'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:orinoco-host-worker-proxy.internal
EXT
openssl x509 -req -in "$d/server.csr" -CA "$d/ca.crt" -CAkey "$d/ca.key" \
  -CAcreateserial -out "$d/server.crt" -days 825 -extfile "$d/server.ext"

openssl genpkey -algorithm ED25519 -out "$d/client.key"
openssl req -new -key "$d/client.key" -out "$d/client.csr" \
  -subj "/CN=orinoco-caddy-proxy"
cat > "$d/client.ext" <<'EXT'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=clientAuth
subjectAltName=URI:urn:orinoco:proxy:caddy
EXT
openssl x509 -req -in "$d/client.csr" -CA "$d/ca.crt" -CAkey "$d/ca.key" \
  -CAserial "$d/ca.srl" -out "$d/client.crt" -days 825 -extfile "$d/client.ext"

rm -f "$d/server.csr" "$d/client.csr" "$d/server.ext" "$d/client.ext" "$d/ca.srl"
chown root:root "$d/ca.key" "$d/server.key"
chmod 0600 "$d/ca.key" "$d/server.key"
chown root:caddy "$d/client.key"
chmod 0640 "$d/client.key"
chown root:root "$d/ca.crt" "$d/server.crt" "$d/client.crt"
chmod 0644 "$d/ca.crt" "$d/server.crt" "$d/client.crt"
EOF
```

The Caddy example uses the resulting fixed paths under
`/etc/orinoco-host-worker-proxy`. Confirm that the Caddy service account can
read `client.key` and traverse the directory, while unprivileged users cannot
read the CA or server private keys. Keep the CA private key root-only and
back it up securely. Configure the Nginx listener with
`ssl_verify_client on` and the exact Caddy subject shown above. Reload only
after `caddy validate` and `nginx -t` both succeed.

The Caddy → Nginx TLS connection must fail if the client certificate is
missing, untrusted, expired or has the wrong identity. A direct request to
127.0.0.1:8082 without the Caddy client certificate must fail during TLS
handshake; it must not reach Orinoco or be able to set the worker verification
headers. Test both the negative direct request and the successful Caddy path
on the disposable acceptance host before enabling pairing.

## Production acceptance and hardening still outstanding

The following protocol and application capabilities are implemented, but have
not yet passed complete deployment acceptance. The one-time token/CSR enrolment
endpoint delegates certificate issuance to
the isolated signer and persists the returned leaf + intermediate chain with
the offline root certificate. The worker validates the exact chain, root
fingerprint, worker identity and CSR public key before storing the bundle.
Host revocation invalidates the active certificate records in the Orinoco
control-plane database and synchronises every issued serial to the signer's
signed CRL. Both heartbeat and certificate-renewal routes validate the current
signer root and CRL before accepting a request; a missing, stale or unavailable
CRL fails closed. The application denies a signer-revoked serial even if Caddy
still completes the TLS handshake. Proxy-level CRL enforcement at Caddy remains
a separate hardening gate. The dedicated Nginx loopback listener on port 8082
exposes only heartbeat and certificate-renewal routes; all other paths return
404. A live Caddy → Nginx → Orinoco mTLS acceptance test and intermediate
rotation rehearsal are still outstanding. The
disposable-VM Test Centre install/reboot/recovery/rollback runner is
implemented and covered by automated tests, but still requires execution
against an actual disposable Ubuntu 24.04 VM. The current Test Centre action
evaluates stored heartbeat evidence only; it does not dispatch remote commands.
The sender has not yet been exercised against a disposable real host and
configured proxy path. The exact trusted-proxy IP must be measured and
configured in the actual deployment; until then both enrolment and heartbeat
ingress fail closed. A Paired host is not Verified. Do not report a host as
Verified until authenticated fresh heartbeat evidence is received.

The reboot acceptance workflow itself is now implemented in the Test Centre
and covered by automated lifecycle tests. Those checks do not replace a live
installer, mTLS proxy, reboot, recovery and rollback exercise on a disposable
Ubuntu 24.04 VM.

The in-memory result of `validate_request_envelope` is not a replay guarantee.
A production dispatcher must call `claim_request` inside the authenticated
request path and must do so before any operation dispatch. If the claim fails,
the request must be rejected. The sequence and request-ID claim must not be
split into separate transactions.

## Required production integration

1. Complete the independent signer integration and acceptance: provision the
   offline root on a disconnected workstation, install the isolated signer
   under its dedicated identity, verify peer-UID/socket permissions, and
   rehearse encrypted backup, staged restore and intermediate rotation.
2. Verify the Caddy → Nginx → Orinoco trust boundary end to end on a disposable
   Ubuntu 24.04 host, including spoofed browser headers, untrusted peers,
   revoked/expired certificates and direct-allocation bypass attempts.
3. Add explicit stale/unavailable heartbeat classification and alert thresholds.
4. Execute the implemented disposable-VM Test Centre acceptance against an
   actual Ubuntu 24.04 VM: prepared/installed/paired lifecycle, package
   integrity, authenticated heartbeat, manual reboot, recovery, rollback and
   permission-boundary checks. Preserve structured evidence and correlated
   logs. Keep destructive tests isolated from customer hosts.
5. Add any future authenticated read-only worker self-check dispatch only after
   the request envelope and atomic replay claims are fully integrated.
6. Keep the first operation allowlist read-only: `worker.status`,
   `host.facts`, `wings.status` (fixed `wings.service` only) and
   `worker.self_check`.
7. Keep arbitrary shell, user-controlled paths, units, URLs, scripts, file
   globs, customer-server actions and privileged service mutations prohibited.
8. Keep consent-gated diagnostics separate; heartbeat connectivity must not
   silently enable additional collection.
9. Complete disposable Ubuntu 24.04 install, reboot, heartbeat, revocation,
   recovery, rollback and permission-boundary acceptance before beta enablement.

Until these are complete, hosts may be paired in controlled testing but must not be marked Verified or enabled for production monitoring.


## Certificate renewal

Worker client certificates have a fixed 24-hour lifetime. The worker timer checks the certificate before each heartbeat and attempts renewal during the final six hours over the existing verified mTLS connection. Renewal is bound to the current certificate fingerprint in the control-plane database and to a new CSR for the same persistent worker key and identity. The signer chooses the new serial and expiry; the worker validates the pinned root, full chain and CSR key before accepting the replacement.

Renewal retries are locally rate-limited to one attempt per 15 minutes. The old certificate remains active until it expires, so a failed update does not immediately strand a worker. The worker commits its certificate file first and its owner-only pairing metadata second; the metadata contains the last committed public certificate chain and allows recovery if the process stops between those writes. Repeated renewal requests for the same CSR are idempotent in the control-plane store.

If the certificate expires before renewal can succeed, the worker fails closed and requires an authorised re-pair. Production acceptance must exercise renewal, lost responses, retry idempotency, process interruption during bundle replacement and the 24-hour expiry boundary.
