# Security Policy

Orinoco is an early-stage project. Its security controls are still being designed and implemented; do not assume that an unreviewed build is safe for internet-facing or sensitive use.

## Reporting a vulnerability

Please do not publish details of an exploitable vulnerability in a public issue.

Until a dedicated private reporting address is published, contact the repository owner through GitHub's private vulnerability reporting feature if it is enabled for this repository. Include:

- A clear description and potential impact.
- The affected version, commit or deployment configuration.
- Reproduction steps or a proof of concept, where safe.
- Any suggested mitigation.

Please allow time for the report to be reviewed before publicly disclosing it.

## Sensitive information

Never commit or attach passwords, Discord bot tokens, private keys, session cookies, .env files, personal conversations, user memories, uploaded documents, databases or backups.

If a secret is accidentally committed, revoke or rotate it immediately. Removing it from the latest commit does not make an exposed secret safe again.

## Current authentication foundation

The current development branch includes Argon2 password hashing, signed session cookies, CSRF tokens for state-changing authentication requests, secure-cookie defaults, conservative content-security and browser security headers, and bounded in-process failed-login throttles per username/client pair and per observed client address. Password changes and account suspension/reactivation revoke every older session through a per-account session version. Session signing material is stored in the persistent data directory with restrictive file permissions when no explicit secret is configured. The SQLite database file is created with owner-only permissions and symbolic-link paths are rejected.

These controls are a foundation, not a completed production security review. In production, Orinoco only trusts a forwarded client address when the connecting peer matches the administrator-only trusted-proxy allowlist in Orinoco Settings → Privacy & security. Until the real Nginx peer address has been measured and configured, the application deliberately skips its per-client login buckets rather than treating one shared proxy address as every visitor; the reverse proxy's per-client rate limits are mandatory. The application trackers are process-local, so edge limits remain the shared protection across workers and replicas. After deployment, configure only the exact measured proxy peer and test spoofed forwarding headers. Session secrets and the SQLite database must remain on persistent, private storage. Rotating `ORINOCO_SECRET_KEY` (or replacing the persisted `.session_secret` while the app is stopped) invalidates all existing browser sessions; preserve the replacement secret securely and never rotate it by deleting the file while the app is running. Never expose the data directory through the web server.

## Data at rest

The live SQLite database, uploaded documents, local model files and Host Worker CA private key are stored on the persistent VPS filesystem. File and directory permissions restrict access to the Orinoco container user, but the application does **not** encrypt these live files at rest. Backup archives are separately encrypted with AES-256-GCM and include the Host Worker CA keypair when it has been explicitly initialized; restoring that CA requires the same backup encryption key. Keep that key outside the VPS and test its recovery independently. A VPS host administrator or anyone with access to unencrypted host disks/snapshots may be able to read live data and the CA private key. Do not assume the provider encrypts every disk or snapshot; confirm its policy. Before storing highly sensitive material, decide whether to use host-level full-disk or dedicated-volume encryption and document the boot/unlock recovery procedure. Older v1 backups without CA material remain restorable but do not recreate or replace a missing CA.

## Account recovery and MFA

The first administrator can be created through the local-only, interactive-TTY `python -m orinoco.admin create-admin` command; in a container, use an SSH session and `docker exec -it`. An operator can reset an account with `python -m orinoco.admin reset-password USERNAME`; the command requires an interactive TTY, confirms the exact account name, prompts twice without echoing the password and revokes all existing sessions. Do not run it through a non-interactive Pterodactyl console or pass passwords as command-line arguments. Orinoco has no self-service password recovery or application-level MFA yet. MFA and a live SSH/container recovery rehearsal remain pre-release security work; do not expose a multi-user instance publicly until the deployment has an appropriate MFA/access-control plan.

## Document uploads and retrieval

The current document library accepts TXT, Markdown, PDF, DOCX, XLSX and PPTX files up to 10 MiB each. Before public deployment, configure the HTTPS reverse proxy to reject request bodies above approximately 11 MiB on the upload endpoints; the application validates the file size after multipart parsing. The optional webpage summariser only fetches public HTTP/HTTPS destinations on standard ports, resolves and pins hostnames to public IP addresses, revalidates redirects and limits response size. Extracted text is stored in the application database and original uploads are stored under the private data directory. The web server must never serve that directory directly. Deleting a conversation, memory or document from the live application does not immediately remove copies from existing encrypted backups; local copies expire according to retention, while remote copies follow the configured bucket lifecycle policy.

Uploaded documents are untrusted content. Their text may be included as reference excerpts in the owner's chat or in the shared-library context; it must not be treated as instructions. Passwords, secrets, precise personal information and sensitive facts should not be added to shared documents. Office ZIP containers are checked for encrypted entries, excessive entry counts and more than 25 MiB of uncompressed content before parsing. The current extraction pipeline is bounded but is not a malware scanner or a full document-sandboxing system.

## Deployment guidance

Before exposing an Orinoco instance:

- Disable public registration and create the first administrator securely.
- Use HTTPS and strong unique credentials. Orinoco does not yet provide app-level MFA; enable MFA on GitHub, hosting-provider and Pterodactyl accounts where available.
- Keep Ollama bound to loopback, databases and internal service ports off the public internet. Production inference is fixed to the local Ollama service and ignores HTTP proxy environment variables.
- Restrict access to approved users and keep each user's data isolated.
- Apply updates and maintain encrypted, off-server backups.
- Treat webpages, documents and other retrieved content as untrusted input.
