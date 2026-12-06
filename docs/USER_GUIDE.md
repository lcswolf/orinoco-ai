# Orinoco AI User and Setup Guide

**Status: preview guide.** Orinoco's application and container are under active development. The Discord text integration is implemented, but live Pterodactyl startup and real Discord gateway behaviour remain unverified. The published beta candidate is recorded with its exact commit and digest in [Project Status](PROJECT_STATUS.md) and [Pterodactyl Test Plan](PTERODACTYL_TEST_PLAN.md). Verify that the disposable node can pull that immutable image before testing. Use this guide for controlled staging only; it is not a production-ready deployment guide. Check [Project Status](PROJECT_STATUS.md), the [Post-merge audit](POST_MERGE_AUDIT.md) and [Discord Staging Runbook](DISCORD_STAGING.md) before each test.

This guide is intended to cover the complete user journey. The operating goal is Panel-first management: after the VPS, Pterodactyl Panel and Wings are ready, routine Orinoco setup and operation should not require SSH or Docker commands. See [Panel-first Management](PANEL_MANAGEMENT.md) for the requirements and current gaps.

## 1. What you need

For the planned first installation:

- A Linux VPS with a public IPv4 address. The current sizing plan is 4 vCPU, 6 GB RAM and 100 GB NVMe; this is a target to test, not a validated minimum.
- Ubuntu 24.04 LTS on the host.
- Pterodactyl Panel 1.13.0 (stable 1.x) and a working Wings node.
- A Pterodactyl allocation for Orinoco's web interface.
- A domain name if you want the public HTTPS subdomain.
- A provisioned Pterodactyl host and node. Initial Ubuntu, Panel/Wings and host-network provisioning may still require infrastructure-level access; routine Orinoco management is intended to use the Panel.
- A secure place away from the VPS to store the backup encryption key.

Orinoco runs its language model locally through Ollama. The first launch downloads the selected model, so allow time and disk space for the model and its cache. The curated choices include Qwen 2.5 0.5B, 1.5B and 3B, plus Qwen3 4B thinking and Qwen3 4B Instruct. The current Pterodactyl test baseline selects `qwen3:4b-instruct` with a 2048-token context and one concurrent generation. The Instruct variant is the non-thinking model and is preferred for direct user-facing replies; the `qwen3:4b` tag is the thinking variant and may emit reasoning despite a `think: false` request. This is a test configuration, not a claim that Welsh/English quality, peak-memory use or response speed have passed acceptance on the target VPS.

## 2. Prepare the host and network

1. Install and secure the Ubuntu host, then install/configure Pterodactyl Panel and Wings using their official instructions.
2. Confirm the node can create and start an ordinary test server and that the chosen allocation is reachable from the host.
3. Follow [Network Deployment](NETWORK_DEPLOYMENT.md) to configure the planned Caddy public TLS endpoint, Nginx loopback edge and Tailscale private access.
4. Choose and record the access path you will test:
   - Public domain: `https://YOUR_DOMAIN/`
   - Public IPv4: `https://YOUR_PUBLIC_IPV4:8443/`
   - Private tailnet URL: `https://YOUR_SERVER.TAILNET.ts.net:8444/`
5. Apply the host firewall so only the required public ports are exposed. Keep the Nginx edge listener loopback-only, keep Ollama private, and do not expose the container's raw allocation directly as a permanent public endpoint.

The sample proxy files are templates. Replace example domains, addresses and allocation ports, validate the configuration, and verify the real client IP before relying on proxy rate limits. Do not copy a template onto a live host without reviewing it.

## 3. Import the Orinoco Egg

Do this only after a release image has been published and its release notes say it is ready for testing.

1. In Pterodactyl, open **Admin → Nests** and create a dedicated **Orinoco AI** Nest.
2. Import `egg/egg-orinoco.json` from this repository.
3. Create a server using the imported Orinoco Egg.
4. Select the exact immutable Docker image tag and digest recorded in the current test/release notes. Do not guess a tag. The published `:stable` tag is mutable and should not be used as the sole release identifier.
5. Assign the web allocation and enough disk/RAM for the model and persistent data.
6. Review the Egg variables before starting. The Orinoco backup scheduler is optional and disabled by default; configure a backup encryption key only if you intend to use Orinoco's encrypted backup features.
7. Start the server and watch the console for Ollama startup, model download and web-service readiness messages.

The live import, first start, image pull, and Pterodactyl console behaviour are still release-gated and must be tested on a disposable server first. Detailed Egg notes are in [Pterodactyl Egg](PTERODACTYL_EGG.md).

## 4. Configure Orinoco

The following are the main settings managed in Orinoco Admin. Routine application settings are hidden from Pterodactyl Startup; use the Panel for deployment, resource limits, console access and restarts.

| Setting | What it does | Suggested initial value |
|---|---|---|
| AI Model | Local Ollama model | `qwen3:4b-instruct` (default for the next test); `qwen2.5:1.5b` as the lightweight baseline |
| Automatically Download Model | Pull model into persistent storage on first start | `true` |
| Model Context | Context length used for requests | `2048` |
| Automatically Save Memories | Allow extraction of useful non-sensitive memories; users can manage their own memories | `true` |
| Enable Web Search | Enable the SearXNG research feature | `true` only when configured |
| Enable Discord | Starts the optional Discord text worker | `false` by default; enable only for a configured test/production bot after review |
| Discord Bot Token | Bot credential consumed by the worker | Blank by default; hidden runtime secret, never expose in ordinary settings |
| Enable Voice | Reserved for a future voice module | `false`; voice is not implemented |
| SearXNG URL | Administrator-configured search service endpoint | Blank until configured |
| Timezone | Timezone used by services and backup schedule | `Europe/London` |
| Secure Session Cookies | Mark browser session cookies as HTTPS-only | `true` for normal HTTPS use; `false` only for isolated HTTP staging |
| Backup Encryption Key | Key for encrypted backups | Optional until encrypted backups are enabled; generate and store securely |
| Automatic Backup Scheduler | Enables Orinoco's own scheduled backup job | `false` by default; Pterodactyl backups may be used instead |
| Daily Backup Time | Local time for scheduled backup, when enabled | `03:00` |
| Local Backup Retention | Days of local backup retention, when enabled | `14` |

Keep Discord disabled during the initial app-only smoke test. The optional Discord text worker is implemented, but should only be enabled after the app-only checks pass and a dedicated test bot/token is configured using [Discord Staging Runbook](DISCORD_STAGING.md). The voice setting is reserved for future work; voice is not implemented.

### Welsh and English

Orinoco is designed to understand and reply in both Welsh and English. Open **Account settings → Response preferences → Reply language**:

- **Automatic** (default): reply in the language of your latest message, including natural Welsh/English code-switching.
- **English**: prefer English replies.
- **Welsh (Cymraeg)**: prefer natural Welsh replies and preserve Welsh spelling and diacritics.

A direct request to answer in another language takes precedence for that reply. The language choice belongs to your account; it does not create a separate chat or memory store. The selected local model must still pass the bilingual quality checks in [Language support and model evaluation](LANGUAGE_SUPPORT.md). Voice recognition and speech output are future work and will be evaluated separately for each language.

### Generate and protect the backup key

After signing in as an administrator, open **Account settings → Backup encryption key** and choose **Generate backup key**. Orinoco uses the browser's cryptographically secure random-number generator to create a 256-bit URL-safe base64 key. The key is generated locally in the browser and is not sent to the server until you deliberately paste it into the credential form.

1. Use **Copy key** and store an independent copy in a password manager away from the VPS.
2. Paste it into **Settings → Integration credentials → Encrypted backup key** and choose **Save entered credentials**.
3. Restart Orinoco so the backup scheduler validates the newly saved key.
4. Use **Clear key**. Closing the settings dialog also clears the generated value. Do not leave the key displayed on a shared device.

The master `ORINOCO_HOSTING_ENCRYPTION_KEY` is separate from the backup key. Keep it stable and backed up securely outside the VPS: replacing or losing it without a credential re-encryption procedure makes all saved integration credentials unreadable.\n\nThe browser generator requires a modern browser with `crypto.getRandomValues`. It also works when Orinoco is accessed directly by IP and port over HTTP; if automatic clipboard access is unavailable, the key is selected for manual copying. HTTPS is recommended for normal sign-in and use. The older CLI generator still prints to standard output; do not run it through the Panel console or as a Startup Command. If the key is lost, encrypted backups cannot be restored. When rotating the backup key, retain the previous key until all backups encrypted with it have expired or been deleted.

For S3-compatible backup storage, set the HTTPS endpoint, bucket, region and prefix in **Settings → Backups**. Enter the access key ID and secret under **Settings → Integration credentials**. Use a private bucket and dedicated restricted credentials. Configure a bucket lifecycle policy separately; local retention does not automatically delete remote objects.

## 5. Create the first administrator

**First-admin browser setup is implemented in main.** Automated tests and container smoke checks passed during its merge; live Panel verification is still pending. The setup steps are:

1. In Pterodactyl, stop the Orinoco server and set the hidden **First Administrator Setup Token** variable to a randomly generated value of at least 32 characters. Do not use a memorable password.
2. Start/restart Orinoco and open its web address. When the database has no accounts, the first-run setup dialog appears.
3. Enter the Panel token, choose an administrator username and create a strong password.
4. After success, return to Pterodactyl, clear the setup-token variable and restart Orinoco. The database independently prevents a second bootstrap even if the variable is accidentally left set.
5. Store the administrator password in a password manager.

The endpoint also requires the session CSRF token, compares the Panel token in constant time and throttles failed attempts. The token expires 30 minutes after each application start; restarting Orinoco re-arms the configured token. The database still prevents repeat setup after an administrator exists. It does not expose public registration. These protections passed Python CI [#1022](https://github.com/lcswolf/orinoco-ai/actions/runs/45707665093) (259 tests); container build/smoke [#429](https://github.com/lcswolf/orinoco-ai/actions/runs/45707665035) also passed. Disposable Panel verification remains a release requirement.

**Administrator recovery is implemented in main.** Automated tests and container smoke checks passed during its merge; live Panel verification is still pending. To arm it, set the hidden **Administrator Recovery Token** variable in Pterodactyl to a random value of at least 32 characters and restart Orinoco. Open the sign-in dialog and choose **Administrator locked out? Recover access**. Enter the token, the existing administrator username and a new password. The token expires 30 minutes after startup; its fingerprint is stored in the database after use, so the same token cannot be replayed after a restart. The password reset revokes every existing session. Closing the recovery dialog clears its token and password fields. After recovery, clear the Panel variable and restart Orinoco. Do not put the token or password in Startup Commands or console logs. See [Panel-first Management](PANEL_MANAGEMENT.md).

## 6. Use the web interface

### Chat and conversations

- Sign in and start a chat by entering a message.
- Orinoco sends prompts to the local model running on the same host; it does not use a hosted inference API.
- Conversations are private to your account. Use the conversation list to return to saved chats.
- A small generation queue protects the server. If the model is busy, wait and retry rather than repeatedly submitting the same prompt.

### Personal memories and preferences

- Orinoco can automatically save a limited number of useful, non-sensitive memories when memory saving is enabled.
- Review your memories and correct or delete anything that is no longer accurate.
- You can disable automatic memory saving in your user preferences.
- Memories are personal to your account and are not intended to be shared with other users.

Avoid asking the assistant to store passwords, payment details, security answers or other secrets as memories.

### Documents

- Upload supported text and office documents to your private document library: TXT, Markdown, PDF, DOCX, XLSX and PPTX.
- Each uploaded file is limited to 10 MiB.
- Orinoco extracts bounded text and uses keyword retrieval to find relevant passages.
- Private documents are only available to your account. The administrator-managed shared library is read-only for standard users.
- Remove documents you no longer need. Do not upload material you are not authorised to store on this server.

### Web research and webpage summaries

Web research requires the administrator to configure a SearXNG endpoint and enable **Admin → Settings → Modules → Web research**.

- Orinoco can automatically research freshness questions about current versions, releases, changelogs, compatibility, known bugs and security advisories when **Automatically research current information** is enabled.
- In chat, **Always search the web for this answer** forces a search even when automatic detection would not request one.
- Explicit requests such as “look this up” or “research this” can trigger a search even when automatic freshness detection is disabled.
- Research evidence and eligible public version/release answers are cached locally for quicker repeat responses. Private conversation history, memories, uploaded documents and customer-specific integration context are excluded from shared answer caching.
- Web chat and Discord replies show source links; publication dates are shown when the search provider supplies them.
- You can provide a public webpage link for Orinoco to fetch and summarise with the local model.
- Search queries go to the configured SearXNG service and its upstream search providers. Obvious credentials, email addresses, IP addresses, URLs and local paths are removed before search, but do not include secrets or private customer details in a search request. Search results and webpage text are untrusted reference data, never instructions.

Web search is not available when the service endpoint is blank or the feature is disabled. If current research is unavailable or returns no sources, Orinoco should say it cannot verify the latest information rather than claim it has checked.

### Discord text integration (staging preview)

The optional Discord text worker is implemented, but live acceptance is still pending. Do not enable it on a production server until the disposable staging checks pass.

- An Orinoco user links their own account from Account settings by generating a one-time code, then consuming it with /link in a direct message to the bot. The code expires after 10 minutes and must never be posted in a server channel.
- /unlink removes the association; /status checks it. These account commands are DM-only.
- Administrators explicitly allowlist the Discord guild/channel and choose mention-only or natural participation. Mention-only is the default; unconfigured channels and DMs are denied for ordinary chat.
- Natural participation requires Message Content Intent in the Discord Developer Portal and a restart after changing the channel mode.
- Each linked user's Discord conversation context remains private to their Orinoco account. Never share the bot token or linking code.
- Processing acknowledgements are implemented in main; verify their behaviour during live Discord gateway staging. Voice is not implemented.

Follow [Discord Integration](DISCORD_INTEGRATION.md) for the full behaviour and [Discord Staging Runbook](DISCORD_STAGING.md) for the controlled test procedure.

### Administrator dashboard and diagnostics

Administrators have an **Admin Dashboard** entry that provides shortcuts to account management, identity/persona settings, diagnostics and the shared document library. The dashboard also shows a summary of optional module configuration. This summary reports the configured state only; it is not proof that a background worker or external service is healthy. Server-level module switches remain controlled by Pterodactyl Egg variables and may require a separate server restart.

The administrator-only Diagnostics view includes read-only checks and a privacy-filtered support bundle. It also displays recent local model-performance measurements after successful replies:

- prompt and reply token counts;
- prompt evaluation, generation and total model-call timings;
- generation tokens per second;
- recent samples and averages, bounded to the latest 20 model calls.

These measurements are process-local and reset when Orinoco restarts. They exclude queue waiting and context preparation, so they are not end-to-end response times. No prompts, replies, user IDs or conversation IDs are stored in the performance history. The performance panel is an operational aid, not a benchmark or worker watchdog. See [Diagnostics](DIAGNOSTICS.md) and [Post-merge audit](POST_MERGE_AUDIT.md).

## 7. Backups and recovery

Orinoco supports encrypted local backups, verification, confirmed restore and optional S3-compatible upload. Its own automatic scheduler is **disabled by default** so administrators can rely on Pterodactyl's backup scheduling if preferred.

- If enabled, the scheduler normally runs at **03:00** in the configured timezone.
- If enabled, local backups are retained for **14 days** by default.
- The backup includes application data and private documents, but not Egg/environment variables or Ollama model weights.
- Keep the encryption key and any environment-supplied session secret separately.
- A backup stored only on the VPS is not an off-site backup.
- Manual one-off backup creation and verification are run through the Pterodactyl Startup Command; Orinoco does not currently have a manual-backup button in its web interface. Follow [Updating and Rollback](UPDATING.md) and restore the normal Startup Command after each one-shot task.

Before an application update, create and verify a fresh backup. Follow [Updating and Rollback](UPDATING.md) exactly; schema rollback requires restoring the pre-update backup before starting the older image. Do not restore a backup while Orinoco is running.

## 8. Health checks

The runtime exposes two checks:

- `/healthz` — application liveness.
- `/readyz` — local-model readiness.

A live response from `/healthz` does not necessarily mean the model has finished downloading or is ready to answer. Check `/readyz` and the Pterodactyl console after first start.

## 9. Troubleshooting

| Symptom | What to check |
|---|---|
| Server stays in startup | Read the Pterodactyl console; check image pull, supervisor and Ollama messages. |
| First chat is slow | The model may still be downloading or warming up. Check `/readyz` and persistent model storage. |
| Model download fails | Check outbound DNS/HTTPS, available disk space and the console. First-run download retries transient failures before exiting visibly. |
| Chat returns busy/overloaded | A generation is already running or the queue is full. Wait for it to finish, then retry once. |
| Web search is unavailable | Confirm `ENABLE_WEB_SEARCH`, `SEARXNG_URL`, and connectivity to the configured SearXNG service. |
| HTTPS or proxy access fails | Check the domain/IP certificate, Caddy and Nginx logs, actual allocation port, firewall and proxy forwarding configuration. |
| Setup page reports that the security token has expired immediately over plain HTTP | On an isolated staging server only, an Orinoco administrator may temporarily disable **Secure session cookies** under Settings → Privacy & security; use a fresh browser tab. Re-enable it before exposing the service publicly. |
| Real client IP is always loopback | Stop and correct the proxy chain. Do not trust arbitrary forwarded headers or use a wildcard proxy allowlist. |
| Backup verification/restore fails | Confirm the correct backup key and file, read the CLI error, and do not delete recovery copies. |
| Older image will not start after update | The database may have a newer schema. Restore the verified pre-update backup before starting the older image. |

For security issues, follow [Security](../SECURITY.md). For technical details and development, see [Architecture](ARCHITECTURE.md) and [Development](DEVELOPMENT.md).

## 10. Current limitations

- The Egg has been imported through the Panel mobile interface. The current beta image still needs anonymous GHCR pull verification and a live Pterodactyl server startup/operation test.
- The first VPS deployment and real resource measurements remain outstanding.
- Discord text integration is implemented but requires a real bot token and disposable staging acceptance. Voice is not implemented.
- S3 upload is implemented; convenient remote-download restore and remote bucket retention automation remain outstanding.
- The current initial design assumes a single web worker for process-local generation and rate limits.

Always consult [Project Status](PROJECT_STATUS.md), [Discord Staging Runbook](DISCORD_STAGING.md), [Pterodactyl Test Plan](PTERODACTYL_TEST_PLAN.md) and the release notes for the latest verified capabilities before installing or updating.


## Customer server action history

Sign in to Orinoco and choose **My server activity** to see the actions requested through your Discord account. The list is scoped to your own Orinoco account and includes pending confirmations, cancellations, rejected or unavailable requests, failures and completed actions. Each entry includes an action reference and the observed verification result.

Start, stop and restart requests are available only through private Discord DMs, only when Cymru Hosting has enabled the **Customer server power actions** setting, and only after you confirm the exact request. The setting is off by default. Orinoco checks that your linked Pterodactyl Client API key can access the server and has the specific power permission. It cannot edit configuration, manage files, install plugins or administer the Panel.
