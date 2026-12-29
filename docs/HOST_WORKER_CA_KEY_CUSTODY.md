# Host Worker CA key custody and lifecycle

## Status

**Selected architecture — implementation and disposable-host acceptance remain outstanding.**

The project will use the two-tier offline-root/isolated-online-intermediate model below. The current implementation still has an online CA key readable by the Orinoco application service account; that implementation is not approved for production. Encrypted backup is recovery protection, not a substitute for key isolation.

## Recommended production model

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

PR #509 adds encrypted backup/restore of the current CA certificate and private key. That is a recovery mechanism, not a custody boundary.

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

## Implementation and release gates

The two-tier model is selected. The remaining work is implementation, not another owner decision:
- replace in-process signing with a fixed-protocol Unix-domain-socket client;
- add the separately versioned signer service, strict peer-credential checks and fixed 24-hour leaf issuance;
- add offline-root and intermediate provisioning/rotation procedures;
- update the worker chain validator and mTLS deployment examples to validate the intermediate chain against the pinned root;
- remove the old app-readable CA key and ensure migrations fail closed rather than silently creating or importing a new root;
- complete signer isolation, rotation, revocation, encrypted recovery and disposable Ubuntu 24.04 acceptance.

Until those gates pass, keep production enrolment disabled and do not publish a production Host Worker release. Beta application testing may continue with Host Worker pairing and production enrolment disabled.