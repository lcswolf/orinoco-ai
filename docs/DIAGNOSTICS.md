# Diagnostics and Support Bundles

**Status: implemented in the repository; live deployment acceptance outstanding.** Structured stdout and bounded persistent logs, read-only diagnostics checks, an administrator-only diagnostics panel, a metadata-only error-log export and a privacy-filtered support ZIP are present in `main` and covered by automated tests. The ZIP includes allowlisted diagnostic results, event metadata and a readable redacted mirror of Orinoco web/Discord-worker structured stdout. It excludes free-form messages, prompts, replies, response bodies and exception text. It does not contain the full Pterodactyl supervisor console or Ollama/llama-server output. A security review and live Pterodactyl/browser verification are still required.

## Goals

Orinoco should make troubleshooting possible through the Pterodactyl Panel and authenticated web interface, without routine SSH access or manual log copying. An administrator should be able to run a local diagnostic check, download one support ZIP, and choose to share it with a support person.

No diagnostic data is sent automatically. Optional Pastebin sharing is an explicit administrator action after a complete preview; there is no background telemetry.

## Operator experience

1. The Pterodactyl Console displays concise startup, warning and error messages.
2. The Orinoco administrator opens **Administration → Diagnostics**.
3. The page shows database, model-service, storage and disk-space checks with pass/warning/fail explanations, plus an administrator-only recent model-performance panel. That panel reports prompt/reply token counts, generation tokens per second and model-call timing for at most 20 process-local samples; it does not measure end-to-end wait time and resets on process restart.
4. **Run checks** performs bounded, read-only checks and reports pass/warning/fail with a short explanation.
5. **Download support bundle** sends a CSRF-protected POST request and creates a bounded ZIP in memory containing diagnostics, a manifest, allowlisted event metadata and a readable redacted mirror of Orinoco web and Discord-worker structured stdout. The mirror is not the full Pterodactyl supervisor console and does not include Ollama/llama-server output.
6. The administrator downloads it and can review it before sharing.
7. The administrator can optionally choose **Preview Pastebin report**, inspect the exact redacted text, and explicitly confirm **Publish unlisted paste**. Orinoco validates a short-lived signed preview token tied to the administrator, selected snapshot size and exact report text before sending it. The token remains valid for 10 minutes; the report is not regenerated at publish time because live diagnostic readings can change between preview and confirmation.
8. The page displays the resulting link and offers a copy action. The ZIP download remains available.

A Panel-only fallback should also be documented for cases where the web interface is unavailable: the operator can retrieve bounded, redacted logs through the Pterodactyl Console/File Manager. Do not require Docker exec or SSH for routine diagnosis.

## Logging

- Use structured records with UTC timestamp, severity, component, event code and request/correlation ID.
- Send concise records to stdout/stderr for the Pterodactyl Console and rotate bounded local log files under the persistent data directory.
- Persistent logs live under the data/logs/ directory beside the configured database. Orinoco web and Discord-worker logs each have an active file plus three 1 MiB rotated backups.
- Log files are UTF-8 and restricted to owner read/write permissions (0600); the log directory is restricted to owner access (0700).
- Refuse a symlink at the active log-file or log-directory path.
- Apply the same credential-redaction filter to console and file handlers before records are emitted.
- If persistent storage is unavailable or read-only, Orinoco continues with console logging and emits a warning; logging failure must not prevent startup.
- The admin error-log download reads only the four expected log filenames without following symlinks, includes WARNING/ERROR/CRITICAL event metadata only, excludes free-form messages and exception text, and is capped at 512 KiB. It includes recent rotated files as well as the active log.
- Sustained high CPU pressure is sampled around completed local inference requests. Two consecutive samples at or above 90% of the container CPU quota produce one `WARNING` event (`performance.high_cpu`); it rearms after a sample below 80%. The downloadable error log includes only the validated CPU percentage, allocated CPU count and inference thread count for this event. It never exports the log message or request content.
- Include stack traces for unexpected server-side exceptions, but pass all text through the redaction layer before persistence or export.
- Avoid logging request bodies, prompts, model replies, uploaded document contents, memory contents, cookies, authorization headers or credentials.
- Use stable event codes for common operational failures (database, migration, model startup/download, model request, backup, restore, scheduler, web research and optional integrations).
- Treat an empty or oversized model final answer as a model-request failure. Do not log prompts, reasoning traces or generated content; return a short user-safe error and do not attempt to persist an invalid answer.

## Support bundle contents

Include only bounded, allowlisted diagnostics:

- Orinoco version, validated source commit when supplied by the deployment, Python version, operating-system family and architecture. Image digests and image build metadata are not currently available to the application exporter.
- Database schema version and a read-only database integrity/availability result; never the database file itself.
- Health/readiness status and component check outcomes.
- Sanitized configuration summary: validated feature enabled/disabled flags, selected model name, context setting and timezone. Invalid values are omitted; raw environment values, credentials and filesystem paths are not exported.
- A bounded sample of recent structured event metadata (timestamp, level, logger, event code and request ID). Free-form messages and exception text are deliberately excluded from the metadata export.
- A readable redacted mirror of recent Orinoco web and Discord-worker structured stdout. It is built only from allowlisted fields (including safe error classifications and selected numeric diagnostics); it omits free-form messages, prompts, replies, response bodies and tracebacks. It does not include independent Pterodactyl supervisor, Ollama or llama-server output.
- Backup scheduler status is read from its bounded private status file and included in diagnostics/support bundles: enabled/disabled/unknown/failed/success state, validated attempt/success timestamps, optional exception class, remote-upload verification and bounded prune count. Raw error messages, backup filenames, bucket names, object keys and credentials are excluded.
- Disk availability for relevant data paths when supported.
- A manifest describing bundle creation time, included files, truncation and redaction policy.

Never include:
- Passwords, password hashes, session tokens, cookies, CSRF tokens, recovery/bootstrap tokens, API keys, Discord tokens, backup encryption keys or S3 credentials.
- Private or shared conversation messages, prompts, model replies, personal memories, document contents, original uploads or database snapshots.
- Raw environment dumps, full request headers, arbitrary process command lines or unrestricted filesystem listings.
- Private IPs, hostnames or URLs unless explicitly necessary and separately disclosed; prefer safe summaries.

## Which log export should be used?

- **Support ZIP:** the best first attachment for an Orinoco issue. It contains diagnostics plus bounded, redacted Orinoco web/Discord-worker event and console-mirror data.
- **Error-log download:** a smaller text summary of WARNING/ERROR/CRITICAL event metadata, including recent rotated Orinoco and Discord-worker files. It does not contain arbitrary log messages or tracebacks.
- **Pterodactyl Console / external service output:** the support ZIP does not collect the full supervisor console or Ollama/llama-server logs. Retrieve those separately through the authorised Panel workflow when the incident requires them, then review and sanitise before sharing.
- **Document library:** do not use it as a log-ingestion system. Log files are not a supported document format, and renaming raw logs to TXT would place sensitive operational data into document retrieval. Use the diagnostics exports instead.

## Security requirements

- Admin-only endpoints and UI; enforce authorization server-side on every request.
- CSRF protection for state-changing/generation actions, including the support-bundle POST endpoint.
- Build bundles from an explicit allowlist, never by archiving a user-supplied path or the whole data directory.
- Resolve paths beneath a fixed diagnostics root; reject symlinks and non-regular files.
- Use atomic temporary-file creation, restrictive permissions, bounded concurrent generation and automatic cleanup/expiry.
- Apply a strict maximum log age, per-file size, total uncompressed size and ZIP size.
- Redact secrets before logs are written and again before bundle export (defence in depth). Redaction must handle common key/value formats, bearer credentials, URL user-info and known configured secret values.
- If redaction cannot confidently sanitize a diagnostic field, omit the field rather than export it.
- Never upload bundles automatically; sharing is an explicit administrator action outside Orinoco.

## Diagnostic checks

Checks should be read-only, time-bounded and report useful explanations:

- Database can be opened; expected schema version; integrity check outcome.
- Ollama process/API reachable; configured model present; model readiness state. If chat fails while readiness passes, inspect the model-request exception and response validation path; readiness proves the model is installed, not that every generation returns valid user-facing content.
- Required persistent directories exist and are writable.
- Disk space for data and model storage where the platform exposes it.
- Backup scheduler state and last success/failure, including a safe failure classification; no backup content or secret storage metadata is read.
- Optional integrations only when enabled; report disabled integrations as skipped, not failed.
- Application liveness/readiness and process supervisor status where available.

Checks must not trigger model downloads, modify user data, run migrations, perform restores or contact external services beyond the configured local integration health endpoints.

## Model-response safeguards and current chat troubleshooting

The local Ollama client disables Qwen3's separate thinking output for chat requests and validates the final assistant response before it is stored. Empty, oversized or detected internal-draft responses are rejected as controlled model-request failures; they must not be shown as normal chat replies or persisted as assistant messages. The internal-draft guard is heuristic and is covered by regression tests, but it is not a guarantee that every model can never produce unsuitable output.

When the browser displays a generic **Load failed** message, an Ollama GIN access-log entry with HTTP 200 only confirms that Ollama answered its local HTTP request. It does not prove that Orinoco validated and returned the final chat response. Capture the surrounding Orinoco application logs and request/correlation ID, then inspect the matching diagnostic event. Do not infer the cause from the Ollama access line alone.

The metadata-only downloadable error-log export is available in the repository and includes allowlisted warning/error event metadata. Sustained high CPU warnings add validated numeric CPU details; prompts, replies, free-form messages and exception text remain excluded. Live Panel acceptance is still outstanding.

## Support bundle console log

The support-bundle download offers two bounded snapshot sizes: **Standard (last 500 lines)** and **Extended (last 2,000 lines)**. The extended snapshot reads a larger bounded window (up to 1 MiB before filtering); the standard snapshot uses a smaller window (up to 256 KiB). The ZIP remains size-limited, and the manifest records the requested snapshot size.

The support ZIP includes `logs/recent-console.log`, a readable, privacy-filtered mirror of Orinoco's own structured stdout, alongside `logs/recent-events.jsonl`. Both are built from the same bounded persistent application log, so request IDs and timestamps can be correlated with inference failure classifications. The console mirror includes safe operational identifiers and allowlisted model failure metadata, but deliberately omits free-form messages, prompts, replies, response bodies and tracebacks.

This is not a byte-for-byte export of the Pterodactyl Console. The application cannot read the Panel's console history from inside its own container, and independent supervisor, Ollama or llama-server output may not be present in Orinoco's persistent application log. For those cases, use the Panel Console/File Manager as a separate diagnostic source. The ZIP manifest documents this scope so the exported file is not mistaken for a complete supervisor log.

## Optional Pastebin sharing

Pastebin publishing is disabled until an administrator saves a developer API key under **Settings → Integration credentials**. Leave it unconfigured to disable external sharing. The key is encrypted at rest and write-only: it is never returned by the admin API, displayed again in the interface, written to diagnostics, or included in the support ZIP. The hidden Egg variable remains a backwards-compatible fallback.

The administrator workflow is deliberately two-step:

1. Select the Standard (500-line) or Extended (2,000-line) snapshot.
2. Choose **Preview Pastebin report**. Orinoco builds the text from the same allowlisted `diagnostics.json` and redacted `recent-console.log` files used in the support ZIP.
3. Review the complete preview. The report preserves headings, timestamps, JSON formatting, indentation and fenced code blocks.
4. Choose **Publish unlisted paste** and confirm the browser prompt. The server verifies the signed preview token and exact report text, including administrator identity, snapshot size and 10-minute expiry. It publishes the reviewed preview itself rather than rebuilding diagnostics that may change between the two steps.
5. Copy the returned link. The ZIP download remains available as an offline alternative.

Pastes are created with Pastebin privacy setting **unlisted** and a **24-hour expiry**. Unlisted does not mean confidential: anyone who obtains the URL can view the paste, and Pastebin is an external service. Never publish if the report could expose information the administrator does not want shared. Only the privacy-filtered support report is uploaded; the raw error-log download and binary ZIP are never sent.

The Pastebin API call has a short timeout, bounded content size and strict response URL validation. API error bodies and credentials are not surfaced to the user or logged. Publishing is never automatic and no paste is created merely by opening diagnostics or previewing a report.

## Tests and acceptance criteria

- A synthetic exception is recorded with a correlation ID and a useful stack trace in the private server log. The admin error-log download includes only validated event metadata, never the message or traceback.
- Known test secrets in headers, URLs, nested structures and exception messages are redacted before disk persistence and bundle export.
- Synthetic private chat, memory and document strings never appear in a generated bundle.
- Bundle contains expected metadata/log/check files and can be opened as a ZIP.
- Non-admin users receive an authorization failure for diagnostics and download routes.
- CSRF, path traversal, symlink, oversized file, concurrent generation and cleanup cases are tested.
- Rotation and total bundle limits are enforced.
- Diagnostic check timeouts do not hang the web application.
- Pterodactyl Console receives useful startup and error output.
- Documentation explains how to generate, review, download and share the bundle through the Panel.

## Delivery sequence

1. Structured logger, correlation IDs, redaction and bounded rotation. (Implemented; verify operational behaviour on a disposable Panel instance.)
2. Diagnostics service and read-only self-checks. (Implemented and covered by automated tests.)
3. Admin-only diagnostics panel, downloadable metadata-only error event summary and downloadable privacy-filtered ZIP. (Implemented in this change; automated tests cover access control, metadata filtering, rotation, symlink refusal and output bounds.)
4. Adversarial privacy/security review and Panel-first documentation. (Initial tests cover ZIP contents, metadata allowlisting and symlink rejection; broader review remains.)
5. Live disposable Pterodactyl test, including the web-UI-unavailable fallback. (Outstanding.)

Do not mark the feature complete until the support ZIP has been inspected for secrets and private content and the complete workflow has been exercised on a disposable Panel instance.


## Persistent operational alert state

The database includes a separate, bounded operational-alert store (schema version 26). Alert keys must exactly match a fixed allowlist of operational components and alert codes; customer/server/resource identifiers and unknown codes are rejected. Current state is capped at 500 records: the oldest recovered records are pruned first, while active records are never evicted and new alerts fail safely if no recovered slot is available. Alert transitions are append-only in a capped 1,000-event history. Repeated active observations update the occurrence count but emit no reminder until the configured cooldown expires; recovery closes an active alert, and a later recurrence opens a new alert episode.

This store is distinct from customer hosting incident notifications and action audit events. It does not store free-form messages, customer names, server names, prompts, credentials or arbitrary diagnostic payloads. The database API exposes a bounded history query (maximum 500 current alert records) and an active-only filter.

This is the persistence and lifecycle foundation only. Periodic producers, administrator alert-history UI, configurable private Discord delivery and delivery-failure handling remain follow-up work. No alert is sent externally by this feature.
