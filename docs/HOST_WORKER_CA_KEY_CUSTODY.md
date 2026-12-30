# Host Worker CA key custody and lifecycle

## Status

**Two-tier architecture implemented; production acceptance remains outstanding.**

The current branch implements an offline root, separately versioned isolated online intermediate signer, Unix-socket signer client, worker-side root pinning and intermediate-chain validation, durable serial revocation ledger, signed CRL and encrypted signer backup/restore staging. The Orinoco web process does not create, load or read the online CA private key. This is materially different from the earlier app-readable CA implementation, which is no longer the supported path. Encrypted backup is recovery protection, not a substitute for key isolation.

## Implemented trust model

Use a two-tier CA with a narrowly isolated online intermediate signer:

1. **Offline root CA:** generated and held offline by the operator. It signs the online intermediate CA certificate and is not mounted into Orinoco, the Host Worker, the container, or the normal backup service.
2. **Online intermediate signer:** a separately versioned, least-privilege host service, not part of the Orinoco web process. Its private key is readable only by the signer identity. The Orinoco application has no filesystem permission to read it.
3. **Orinoco issuer client:** submits a bounded CSR and an authenticated, server-side enrolment context over a local Unix-domain socket. The signer independently validates the request profile and issues only short-lived Host Worker client certificates. It does not accept arbitrary subject names, SANs, validity periods, extensions or CA requests from the caller.
4. **Worker identity:** the leaf certificate contains only the worker public-key-derived identity. The control plane separately binds that certificate to the immutable installation, tenant and host record in its database. The worker pins the offline root fingerprint during explicit pairing and validates the intermediate-to-root chain; it does not trust a caller-supplied chain without that pin.
5. **Short-lived leaf certificates:** target a 24-hour lifetime with renewal well before expiry, subject to the final availability/recovery design. Certificate renewal must not silently create a new host identity or bypass revocation.

The signer must expose only a fixed issuance operation. No generic signing API, arbitrary file path, shell, root credential, remote TCP listener or web-accessible private-key endpoint is permitted.

## Signer boundary

- Run as a dedicated non-login system user with a private key directory readable only by that user.
- Use a root-owned service unit and socket with restrictive owner/group/mode; authenticate the connecting Orinoco service using Unix peer credentials.
- Keep the signer implementation and protocol separately versioned from the main application.
- Validate CSR signature, key type/size, requested SAN set, installation/tenant/host binding, enrolment token state, expiry and one-time consumption before signing.
- Enforce server-side limits for certificate lifetime, renewal window, request size, issuance rate and concurrent operations.
- Write an append-only issuance/revocation audit record without private key material, enrolment secrets or raw tokens.
- Fail closed if identity, time, storage, trust chain or policy state cannot be verified.
- The signer never performs host installation, worker commands, Wings operations or customer-server actions.

A hardware-backed key store/HSM may be evaluated later, but it is not a prerequisite for the first isolated signer if the service and key permissions are independently reviewed and tested.

## Rotation and revocation

- **Intermediate rotation:** provision a new intermediate certificate signed by the offline root, publish an explicit trust bundle, and support a bounded overlap period. New issuance uses only the active intermediate; old certificates remain accepted only during the declared overlap and only if not revoked.
- **Root rotation:** requires an explicit operator-led trust-bundle update and a staged overlap. Never replace the root silently during application update or backup restore.
- **Worker certificate revocation:** persist a certificate fingerprint/serial denylist and check it on every authenticated heartbeat and operation. Revocation must take effect without waiting for certificate expiry.
- **Lost signer or suspected compromise:** stop issuance, revoke the affected intermediate, publish a replacement trust bundle through an authenticated admin procedure, and re-pair affected workers. Do not automatically regenerate a CA and continue.
- **Expiry:** short-lived leaf certificates limit exposure during temporary disconnection; renewal failure makes the worker stale/unavailable, never implicitly trusted.

## Backup and recovery

The separately versioned signer includes authenticated encrypted backup and staged restore. The archive contains the online intermediate private key, public chain, revocation ledger and signed CRL; it never contains the offline root private key. Restore verifies the encrypted payload and certificate/CRL relationships into a new staging directory and does not automatically activate it. This is a recovery mechanism, not a custody boundary.

For the recommended model:
- Back up the offline root separately using the operator's offline key-management procedure.
- Back up the intermediate signer key only in an encrypted archive; the backup encryption key must be held separately from the Orinoco host and backup destination.
- Record certificate fingerprints, serial ranges, validity windows, active/retired status and the trust-bundle version in the manifest. Never put private key bytes or passphrases in the manifest.
- Restore into a private staging directory, verify the full chain and key match, then require an explicit operator activation step.
- Preserve the previous signer and trust bundle for rollback, but do not reactivate a revoked or compromised CA.
- Rehearse recovery on a disposable Ubuntu 24.04 VM with Orinoco, signer and worker in separate service identities.

## Required acceptance tests

1. Orinoco's service identity cannot read the signer private key.
2. Unauthorised local users cannot connect to the signer socket.
3. Malformed, oversized, expired, replayed, wrong-tenant, wrong-host and wrong-installation CSRs are rejected.
4. The signer refuses caller-selected SANs, CA constraints, extended key usages and validity periods outside the fixed profile.
5. Concurrent/replayed enrolment requests issue at most one certificate.
6. Revocation immediately blocks a previously valid worker certificate.
7. Rotation overlap accepts only the explicitly configured old/new chains and rejects retired or revoked chains.
8. Signer outage or unavailable trust state fails closed without silently generating a new CA.
9. Encrypted backup restore preserves the exact expected chain and fingerprints; rollback restores the previous valid state.
10. A disposable VM can recover the signer and worker after reboot and loss of network, without granting the web process root access.

## Remaining implementation and release gates

The core two-tier signer implementation is in place. The remaining work is deployment acceptance and hardening:
- publish the independent worker and signer release archives, verify their exact SHA-256 digests and pin those digests in the application manifests before enabling installer preparation;
- verify signer socket owner/group/mode and actual host-visible Orinoco UID through SO_PEERCRED on a disposable Ubuntu 24.04 host;
- complete live Caddy → Nginx → Orinoco worker mTLS acceptance, including renewal and direct-allocation bypass checks;
- enforce the latest signed CRL at the TLS verifier, with stale/unavailable CRL fail-closed behaviour; application-side CRL checks alone do not reject a revoked certificate at the TLS handshake;
- implement and accept intermediate rotation overlap and retired-chain rejection;
- activate a staged signer backup restore only through an explicit operator procedure and rehearse rollback;
- complete a real disposable Ubuntu 24.04 reboot, recovery, rollback and permission-boundary acceptance;
- measure Pterodactyl/Wings socket mount and UID/GID behaviour independently from Docker Compose.

Until those gates pass, keep production enrolment and fleet enablement disabled. Beta application testing may continue with the Host Worker release bootstrap disabled and only controlled disposable-host testing.