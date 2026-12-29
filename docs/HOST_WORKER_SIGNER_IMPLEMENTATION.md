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
