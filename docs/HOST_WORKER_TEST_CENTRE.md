# Host Worker Test Centre

## Current implementation status

The administrator Host Worker inventory, secure pairing workflow, evidence-based Test Centre verification and disposable-VM reboot acceptance controls are implemented in the current Host Worker integration (PR #520).

This is not a remote shell or a host automation console. The web process never receives root credentials and cannot run the privileged worker installer, reboot a host, restart systemd services, restart Wings, change Panel allocations or retrieve customer logs.

The worker and isolated signer remain separately versioned host components. The application installer bootstrap stays disabled until the exact release archive has been published, independently verified and its SHA-256 digest pinned in the application manifest. Do not bypass that gate with a moving URL or an unverified artifact.

## Where to find it

Open **Admin dashboard → System diagnostics → Host Worker installation & fleet**.

The section provides:
- a version-pinned installer status and copy-only installer preparation when a verified release is configured;
- an isolated signer status check and public root-certificate export;
- customer-bound host registration, disposable-test-VM designation and host inventory;
- one-time pairing-token generation and a pairing command that does not contain the token;
- authenticated heartbeat inventory and certificate revocation;
- evidence-based Test Centre verification;
- a separate reboot acceptance workflow for hosts explicitly registered as disposable test VMs.

A host record is not proof of installation. A generated or copied installer is not proof of installation. A successful pairing is not proof of health. Only fresh authenticated evidence and a successful Test Centre verification can move a paired host to Verified.

## Evidence-based verification

The Test Centre verification endpoint evaluates the latest stored authenticated evidence. It checks the host and installation binding, active/revoked/expired certificate state, certificate fingerprint, heartbeat freshness and sequence, expected worker version, worker service and timer state, self-check result and clock skew.

The run records:
- a stable run identifier and correlation identifier;
- start and completion timestamps;
- each bounded check and its pass/fail state;
- a safe failure category and concise result;
- the resulting host lifecycle state.

A successful run can mark a paired host Verified. A failed run leaves it Paired and records the failure; it does not hide the failure by reusing a previous successful result. A heartbeat alone does not mark a host Verified.

This is an evaluation of evidence already received. It does not issue remote commands or request additional diagnostics. Heartbeat data remains a fixed bounded schema; enhanced diagnostics require a separate owner-consent workflow.

## Disposable VM reboot acceptance

A host must be explicitly marked **Disposable test VM** when its record is created. The designation is not inferred from its name, owner or heartbeat. Production-labelled records do not receive the reboot acceptance controls.

The reboot test is a two-stage evidence check:

1. Select **Start reboot acceptance** for the disposable VM. Orinoco records the current boot UUID, heartbeat sequence and a time-bounded pending test.
2. Reboot the VM manually through its cloud-provider console or host console. Orinoco does not issue the reboot.
3. After the VM has returned and the worker timer has sent a new authenticated heartbeat, select **Check post-reboot heartbeat**.
4. The Test Centre verifies that the boot UUID changed, the heartbeat sequence advanced, the heartbeat is fresh, and the expected worker version, service, timer and self-check remain healthy.
5. The result and correlated evidence are recorded in the host event history. A privacy-filtered JSON evidence report can be downloaded from the UI.

If the VM has not rebooted, the heartbeat has not advanced, the new boot UUID is missing, or the post-boot checks fail, acceptance does not pass. The pending run expires; start a new run only when the disposable VM is ready.

The reboot acceptance does not itself mark the host Verified. Run ordinary Test Centre verification separately after the reboot acceptance passes.

## Deployment and trust boundaries

The required deployment has two distinct TLS trust paths:
- Host Worker client mTLS from the worker to the dedicated worker-only Caddy hostname, validated against the offline-root trust chain.
- Local Caddy-to-Nginx proxy mTLS, using a separate proxy-only client certificate. Loopback by itself is not treated as authentication.

The normal browser/admin listener returns 404 for worker heartbeat and renewal routes. The optional worker Nginx listener accepts only those fixed routes and requires the exact Caddy proxy identity. The application independently checks the worker certificate fingerprint, worker URI identity, active host binding and current signer revocation state.

The signer is a separately versioned host service. Orinoco receives access only to its restricted Unix socket, not its state directory or private keys. The default Compose stack does not mount the signer socket. An optional Compose overlay requires a measured socket GID; host-visible UID/GID and peer-credential behaviour still require disposable-host acceptance. Pterodactyl/Wings needs a separate measured mount and permission test; do not assume Compose settings apply to Panel-managed containers.

## Available and deliberately unavailable actions

Available in the current UI:
- register/list/revoke a host record;
- generate a short-lived, single-use pairing token;
- prepare a copy-only pairing command;
- refresh stored host evidence;
- run Test Centre evidence verification;
- start/check disposable VM reboot acceptance and export its structured evidence.

Not exposed as remote actions:
- arbitrary shell or command execution;
- arbitrary file or log retrieval;
- worker installation, upgrade or uninstallation by the Orinoco web process;
- systemd service restart or repair;
- VM reboot;
- Wings or customer-server actions;
- enhanced diagnostics without a separate consent and authorisation design.

Installer and recovery scripts remain explicit administrator-run host operations. The installer bootstrap is unavailable until the independently published archive digest is pinned and verified.

## Remaining acceptance gates

- [ ] Publish and pin exact worker and signer release archives with verified SHA-256 digests; verify the UI install preparation against those immutable releases.
- [ ] Complete an actual disposable Ubuntu 24.04 host installation, signer provisioning, socket permission and peer-credential acceptance.
- [ ] Complete live worker pairing, Caddy → Nginx → Orinoco mTLS heartbeat and renewal tests on the disposable host.
- [ ] Demonstrate that direct local requests without the Caddy proxy client certificate fail, and that revoked/expired/untrusted worker certificates are rejected.
- [ ] Complete worker certificate revocation enforcement at the TLS verifier and test stale/unavailable CRL fail-closed behaviour.
- [ ] Complete intermediate certificate rotation and overlap acceptance.
- [ ] Complete reboot acceptance from the admin UI and retain its structured evidence.
- [ ] Complete signer backup/restore activation and rollback rehearsal on the disposable host.
- [ ] Verify Pterodactyl/Wings socket mount and UID/GID mapping separately; leave signer access disabled if mapping cannot be proven.
- [ ] Keep Host Worker production enrolment and fleet enablement disabled until these gates pass.

## Operator safety

Use only a disposable Ubuntu 24.04 VM for the first full integration acceptance. Never run installation, recovery, rollback or reboot tests against a production Game Panel/Wings node. Keep the worker and signer independent of the Orinoco application container. No root credential, private CA key or signer private key may be exposed to the Orinoco web process.

Do not collect raw host logs by default. The heartbeat and Test Centre evidence are bounded and structured. Any future log or detailed diagnostic collection must be a separate owner-consent workflow, with scope, expiry, redaction and collector-side authorisation enforced before collection.
