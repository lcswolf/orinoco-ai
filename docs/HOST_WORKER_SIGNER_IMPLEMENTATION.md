# Host Worker isolated CA signer

Status: first implementation slice; not production-enabled.

## Security boundary

The signer is a separately versioned Python component. It runs under a
non-login, non-root identity and owns the online intermediate private key.
The Orinoco web process is an explicitly allow-listed Unix-socket client and
never receives the private key or a signing primitive.

The offline root private key is not provisioned by this service and must never
be present on the Orinoco host. The signer needs only the root public
certificate, intermediate certificate and intermediate private key.

## Protocol

The local socket accepts one newline-delimited JSON request, capped at 16 KiB.
Linux SO_PEERCRED is checked against the configured Orinoco application UID.
Only two exact operations are accepted:

- `status`: returns the public root certificate and SHA-256 fingerprint.
- `issue_worker_certificate`: accepts a worker ID and public CSR.

The signer independently checks CSR signature, Ed25519 key type, exact CN,
exact single URI SAN and absence of additional extensions. It chooses the
certificate serial, 24-hour lifetime, client-auth EKU, key usage and all
certificate constraints. Callers cannot supply SANs, extensions, validity,
serials, paths or arbitrary signing data.

Issued certificates are returned as leaf + intermediate PEM; the trust
certificate is the offline root. The append-only audit records public
identifiers, serial, fingerprint and expiry only.

## Provisioning and acceptance still required

This slice intentionally does not create a root CA or silently provision a
signing key. A separately reviewed operator provisioning command must generate
an offline root on an offline workstation, generate the intermediate key and
CSR under the signer identity, have the offline root sign that CSR, and install
only the intermediate key/certificate and public root certificate.

Before production enrolment is enabled, add and test: the application-side
socket client, root/intermediate chain validation in the worker, certificate
revocation and rotation, encrypted intermediate-key backup and staged restore,
systemd socket ownership/peer UID deployment, and disposable Ubuntu 24.04
end-to-end acceptance. Until those gates pass, the existing local-CA issuer
must remain disabled and this signer must not be considered production-ready.


## Operator provisioning sequence

Provisioning is deliberately split across two trust zones.

1. On a disconnected operator workstation, run `python scripts/host-worker-create-offline-root.py --output-dir /absolute/path/host-worker-root-v1`. The script prompts for a strong passphrase and creates an encrypted root private key (0600) and public root certificate (0644). Keep the private key and its encrypted backup offline.
2. On the signer host, under the dedicated signer identity, run `python scripts/host-worker-prepare-intermediate.py --state-dir /var/lib/orinoco-host-worker-signer`. This creates an unencrypted Ed25519 intermediate private key (0600) and a CSR (0600). The private key never leaves this host.
3. Transfer only `intermediate.csr.pem` to the offline workstation. Sign it with the constrained profile:
   `python scripts/host-worker-sign-intermediate.py --root-key /absolute/path/host-worker-root-v1/host-worker-offline-root-key.pem --root-cert /absolute/path/host-worker-root-v1/host-worker-offline-root-cert.pem --csr /absolute/path/intermediate.csr.pem --output /absolute/path/intermediate-cert.pem`.
4. Transfer the public `intermediate-cert.pem` and `host-worker-offline-root-cert.pem` back to the signer host. Install them as `intermediate-cert.pem` and `root-cert.pem` in the signer state directory, owned by the signer user, mode 0644. Keep `intermediate-key.pem` owned by the signer user, mode 0600. Never transfer the root private key.
5. Configure the Orinoco application service account's numeric UID in the root-owned `/etc/orinoco-host-worker-signer.conf` (0640). The Orinoco service account must be a member of the `orinoco-host-worker` group to connect to the 0660 socket. The signer service must run as a dedicated non-root user and must not share its private-key directory with Orinoco.
6. Start the signer service and confirm the local status operation reports the expected root fingerprint. Pairing must separately pin that fingerprint; a status response alone is not an authorisation to enrol a host.

The provisioning scripts refuse to overwrite existing key/CSR/certificate outputs. Re-keying or replacement is a separately reviewed rotation operation, not a rerun of first-time provisioning.

## Runtime and trust limitations

- The signer socket is local-only; no TCP listener is created. The service checks Linux peer credentials on every accepted connection and only accepts the configured Orinoco UID.
- The socket directory must be a real signer-owned directory. The issuance audit directory and file must be signer-owned and private.
- The app client validates the returned root fingerprint, self-signature and root constraints. On issuance it verifies the exact leaf + intermediate + pinned-root chain, worker CN/SAN, client-auth EKU, CA path lengths, validity and certificate metadata before returning material to the enrolment flow.
- The intermediate is fixed to a one-year certificate and leaf certificates to 24 hours. Rotation overlap, revocation distribution to the mTLS verifier and encrypted signer-key backup/restore are still outstanding; do not enable production pairing until those are implemented.


## Encrypted backup and staged recovery

The independent signer package exposes `orinoco-host-worker-signer-backup`.

- Create an encrypted backup from the signer state directory with `orinoco-host-worker-signer-backup create --state-dir /var/lib/orinoco-host-worker-signer --output /absolute/secure/path/signer-backup.enc`.
- The command prompts twice for a passphrase of at least 20 characters. It uses Scrypt key derivation and AES-256-GCM authenticated encryption. The offline root private key is never included.
- The backup contains the online intermediate private key, public intermediate/root certificates, revocation ledger and signed CRL. A SHA-256 manifest is authenticated inside the encrypted payload.
- Restore only to a new staging directory with `orinoco-host-worker-signer-backup restore --backup /absolute/secure/path/signer-backup.enc --staging-dir /absolute/path/signer-restore-staging`.
- Restore verifies authenticated decryption, every file digest, key/certificate match, root/intermediate constraints, signatures, CRL signature and ledger agreement. It creates a private staging directory and does not overwrite or activate the running signer state.

The encrypted backup and its passphrase must be stored separately. Restore activation, rollback and a disposable-host recovery rehearsal remain required before production use.

## Revocation behaviour

The signer maintains a private, durable serial ledger and publishes an intermediate-signed CRL with a monotonically increasing CRL number and 24-hour freshness window. The only revocation request is `revoke_worker_certificate` with a decimal certificate serial; caller-provided reason, path, lifetime or certificate fields are rejected. Repeating a revocation is idempotent.

The Orinoco client validates the CRL signature, issuer, freshness and CRL number. The worker mTLS verifier still needs to load and enforce the latest CRL before this revocation path can be considered effective end-to-end. A signer CRL update by itself does not terminate an already-established TLS session.


## Container and Pterodactyl deployment boundary

The signer is a host-side service and the Orinoco app may run inside a container. In that deployment, the app must receive **only the signer socket**, never the signer state directory or key files. Bind-mount the host socket directory `/run/orinoco-host-worker-signer` into the app container at the same path, read-only, and make the container's Orinoco process a member of the matching `orinoco-host-worker` group. Configure `ORINOCO_APP_UID` with the UID that Linux `SO_PEERCRED` actually reports for the app process on the host.

Container user-namespace remapping can change the host-visible UID/GID. Do not guess the mapping: verify it on the disposable acceptance host before allowing the signer socket. If the mapping cannot be established safely, fail closed and do not enable signer access. Never mount `/var/lib/orinoco-host-worker-signer`, the intermediate key, or the audit directory into the Orinoco container. The app's read-only socket mount must not permit it to replace or unlink the socket.
