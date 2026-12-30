# Host Worker Ubuntu 24.04 install and acceptance runbook

## Current status

Host Worker 0.3.0 now includes local identity preparation, one-time secure pairing, certificate renewal, bounded authenticated heartbeat delivery and boot-UUID reporting. The Orinoco admin UI includes host inventory, pairing-token preparation, evidence-based Test Centre verification and disposable-VM reboot acceptance.

The worker remains a separately versioned host component. Its privileged installer is never bundled into the Orinoco application image and is never executed by the Orinoco web process. The isolated intermediate signer is a second separately versioned host component; its private key and offline root private key must never be exposed to the application container.

The installer bootstrap remains deliberately unavailable until the exact worker and signer release archives have been published, independently verified and their SHA-256 digests pinned in the application manifests. CI artifacts are useful for controlled staging tests, but they are not public releases and must not be treated as production install sources.

**Use only a disposable Ubuntu 24.04 VM for first installation, pairing, reboot, recovery and rollback acceptance. Never use a production Game Panel/Wings node.**

## Prerequisites

- A disposable Ubuntu Server 24.04 x86_64 VM with systemd and a snapshot/rebuild path.
- A current Orinoco build containing the Host Worker admin integration.
- A dedicated worker-only HTTPS hostname, separate from the browser/admin hostname.
- A Caddy/Nginx deployment configured with both worker-client mTLS and the separate local Caddy-to-Nginx proxy mTLS identity.
- The offline root CA public certificate and its independently verified SHA-256 fingerprint. Keep the offline root private key on the disconnected operator workstation.
- The separately built worker and signer CI artifacts from the exact PR head, with their GitHub artifact digests and internal SHA256SUMS entries verified.
- An administrator who can run the host installers explicitly with sudo.

Do not proceed if the artifact SHA does not match, the signer socket owner/group/mode is uncertain, the host-visible Orinoco UID cannot be measured, or the worker-only proxy boundary has not been validated. Leave pairing disabled until those facts are established.

## Obtain and verify the exact-head packages

Open the successful **Host Worker independent release** and **Host Worker signer independent release** workflow runs for the exact PR head being tested. Download the corresponding artifacts from the Actions run. Do not use artifacts from an older commit or an artifact with an expired/unknown digest.

For each downloaded Actions ZIP:
1. Verify the ZIP against the digest shown by GitHub.
2. Extract the ZIP in a private staging directory.
3. Verify the release archive against the matching SHA256SUMS entry.
4. Inspect the included RELEASE/package metadata and confirm the component version matches the Orinoco release manifest.
5. Keep the artifact and commit SHA in the acceptance evidence.

The worker package should identify itself as version 0.3.0. The isolated signer package is independently versioned as 0.1.0. Do not rename an archive or edit its metadata to make a version mismatch appear valid.

## Install the isolated signer first

The signer runs on the Orinoco host, outside the Orinoco application container, under its own non-login service identity. It owns the online intermediate private key. The Orinoco application must never be able to read the signer state directory or key.

Follow the operator procedure in [Host Worker signer implementation](HOST_WORKER_SIGNER_IMPLEMENTATION.md):
- create the encrypted offline root on a disconnected workstation;
- prepare the intermediate key and CSR on the signer host;
- have the offline root sign the constrained intermediate CSR;
- transfer only the public root and signed intermediate certificate back to the signer host;
- install the signer using the separately verified signer package;
- configure the exact measured Orinoco application UID and dedicated signer socket group;
- verify signer status and root fingerprint.

Do not copy the offline root private key to the server. Do not mount the signer state directory into the Orinoco container. The optional Compose overlay mounts only the socket directory and requires a measured numeric socket GID. Pterodactyl/Wings needs a separate verified mount and peer-credential acceptance.

## Install the Host Worker

Run the verified worker package installer explicitly on the disposable host as an administrator. The installer creates the dedicated unprivileged worker account and systemd service/timer. Orinoco does not receive sudo credentials and does not execute the installer.

After installation, confirm:
- the systemd timer is enabled and active;
- the worker service is a bounded oneshot under the dedicated unprivileged account;
- heartbeat state is private and owned by the worker account;
- the package version is 0.3.0;
- the service runs successfully and reports a valid boot UUID.

Do not mark the host Installed or Verified based only on a copied command or successful installer exit. Pairing and fresh authenticated heartbeat evidence are separate lifecycle states.

## Pair through the administrator UI

In Orinoco, open **Admin dashboard → System diagnostics → Host Worker installation & fleet**.

1. Register the disposable VM and explicitly select **Disposable test VM**.
2. Confirm the signer status and public root fingerprint.
3. Confirm the dedicated worker hostname is valid and differs from the browser/admin hostname.
4. Generate a short-lived, single-use pairing token.
5. Copy the displayed pairing command. The command must not contain the token; the worker prompts for it interactively.
6. On the disposable host, run the command as the dedicated unprivileged worker account, not as root. Keep the worker private key on that host.
7. Refresh the Orinoco host inventory and wait for an authenticated heartbeat.

The host should remain Paired until Test Centre verification passes. Do not copy tokens into chat, shell history, support tickets or logs. If a token expires or is consumed unsuccessfully, revoke/replace it through the admin UI rather than reusing it.

## Test Centre verification

Select **Run Test Centre verification** for the paired host. The check evaluates stored authenticated evidence: certificate and installation binding, revocation/expiry, heartbeat freshness and sequence, expected worker version, service/timer state, self-check result and clock skew.

The result must show a stable run ID, correlation ID, timestamps and bounded pass/fail checks. A failed run leaves the host Paired. Do not treat a heartbeat or a previous successful run as current verification.

## Disposable VM reboot acceptance

The reboot test is available only for a host explicitly registered as a disposable test VM.

1. Select **Start reboot acceptance**. Orinoco records the current boot UUID and heartbeat sequence.
2. Reboot the VM manually through the cloud provider or host console. Orinoco does not issue a reboot.
3. Wait for the worker timer to run after boot and send a fresh authenticated heartbeat.
4. Select **Check post-reboot heartbeat**.
5. Confirm the new boot UUID differs from the baseline, the heartbeat sequence advanced, and the worker version, service, timer and self-check remain healthy.
6. Export the structured JSON evidence report and record the VM/provider, exact PR SHA and package digests.

A failed or expired run must remain failed/expired; it must not be silently marked passed. Reboot acceptance is separate from ordinary Test Centre verification and does not itself mark the host Verified.

## Controlled recovery and rollback

Run recovery and rollback only on the disposable VM. Use the scripts in the exact verified worker release package and follow their documented confirmation prompts. Record the result and verify that the worker state is preserved or purged only when explicitly requested.

The GitHub-hosted Ubuntu 24.04 workflow verifies installation, systemd timer/service state, failed-run recovery, rollback and reinstall. That CI result is not a substitute for the real disposable-VM acceptance described above.

## Security limitations and release gates

- Stock Caddy validates the worker certificate chain but does not enforce CRL revocation at the TLS handshake. Application-side signer CRL checks are present; TLS-level revocation enforcement remains a production gate.
- Intermediate certificate rotation and overlap acceptance remain outstanding.
- Signer socket peer UID/GID must be measured on the real host. Docker Compose and Pterodactyl/Wings must be accepted separately.
- Signer backup restore is staged and does not automatically activate. Real restore/rollback rehearsal remains outstanding.
- The admin install bootstrap stays disabled until exact worker and signer release archives are published and their digests are pinned in the application.
- Production enrolment and fleet enablement remain disabled until all live host acceptance gates pass.

Do not run recovery, rollback, certificate-rotation or reboot tests against a customer production host. Do not enable enhanced diagnostics through heartbeat. Any future log collection remains a separate owner-consent workflow.
