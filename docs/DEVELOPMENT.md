# Development

This guide covers the custom interface, authentication, local chat, per-user response preferences, administrator-managed core persona, personal memory, document handling and optional web research. Orinoco is not yet production-ready.

## Requirements

- Python 3.12
- Git
- Optional: a local Ollama service for model responses
- Optional: a SearXNG instance for web search

## Dependency locks

`requirements.txt` and `requirements-dev.txt` are the editable dependency inputs. The generated `requirements.lock` and `requirements-dev.lock` files include SHA-256 hashes; do not edit those lock files by hand. The [dependency-lock workflow](../.github/workflows/dependency-lock.yml) compiles all three locks, verifies hash-based installation with `--require-hashes`, and audits runtime, development and optional Discord dependencies with `pip-audit`. Pull requests validate locks without writing to their branches. On main, the workflow pushes a dedicated `automation/dependency-locks` proposal branch and attempts to open or update a review PR; GitHub repository policy must permit Actions to create pull requests for that final step to succeed. If that setting is disabled, the branch is still pushed but an owner/maintainer must open the PR manually. Never merge generated lock files without reviewing the diff and exact-head CI. The lock compiler is pinned to `pip-tools==7.7.0` in both the workflow bootstrap and `requirements-dev.txt`; its resolved dependencies are captured in `requirements-dev.lock`.

## Run locally

From the repository root:

```bash
python -m venv .venv
python -m pip install --require-hashes -r requirements.lock
ORINOCO_COOKIE_SECURE=false uvicorn orinoco.main:app --host 127.0.0.1 --port 8000 --reload
```

On Windows PowerShell, set the development-only cookie override in the current
terminal before starting the server:

```powershell
$env:ORINOCO_COOKIE_SECURE = "false"
python -m uvicorn orinoco.main:app --host 127.0.0.1 --port 8000 --reload
```

Open `http://127.0.0.1:8000/`. Sign in to use chat. The cookie override is for local HTTP development only; keep the secure-cookie default enabled behind HTTPS in production. The interface checks `/readyz` for the configured local Ollama model. `/healthz` checks only that the web process is responding.

Chats, memories and documents are scoped to the signed-in account. The chat API uses local Ollama on loopback and does not call an external AI inference API.

## Account bootstrap

Create the first administrator locally:

```bash
ORINOCO_DATABASE_PATH=./data/orinoco.sqlite3 python -m orinoco.admin create-admin
```

The command asks for a username and password interactively. Use a password of at least 12 characters. Administrators can create standard accounts from account settings. Public self-registration is disabled.

If an account password is lost, an operator can reset it locally with `python -m orinoco.admin reset-password USERNAME`. This requires a real interactive terminal (TTY), asks you to confirm the exact username, and revokes all existing sessions. For a container, use an SSH session to the VPS and run `docker exec -it CONTAINER_ID python -m orinoco.admin reset-password USERNAME` after identifying the Orinoco container with `docker ps`. Never put the password in a command argument, environment variable or Pterodactyl startup command.

## Personal memories

Each account is limited to 100 personal memories by default. Administrators can change the per-user allowance in Orinoco Settings → Application settings → Capacity & storage; saved values take effect after restarting Orinoco. Manual and automatic memories share the same allowance. When full, manual creation returns HTTP 409 and automatic extraction quietly skips new entries without failing the chat. Orinoco can extract durable, non-sensitive personal facts after a chat turn. The extraction prompt excludes sensitive categories and instructions; a second filter rejects common sensitive financial/identity terms and prompt-injection patterns that try to override system rules or expose secrets. This is defence in depth, not a guarantee that every sensitive fact can be recognised. Users can review, edit and delete their own memories. Automatic extraction uses an additional local model request. It can be disabled globally with `AUTO_SAVE_MEMORIES=false` or independently by each user in Settings; the per-user choice takes precedence by skipping extraction for that account. Per-user response preferences (bright/calm/professional voice, friendly/direct/playful tone and concise/balanced/detailed answers) and the automatic-memory choice are stored in SQLite and applied only to that account. Administrators can edit the shared core persona and humour level; safety and privacy guardrails are appended after custom style guidance.

## Document libraries

Signed-in users can upload private TXT, Markdown, PDF, DOCX, XLSX and PPTX files (maximum 10 MiB each). Administrators can upload to the shared read-only library. Extracted text is stored in SQLite and indexed with FTS5. Chat retrieves bounded excerpts only from the current user's private documents and the shared library. Scanned PDFs without embedded text are not OCR-processed.

## Web research

The Research page uses a configured SearXNG instance. Set:

```bash
ENABLE_WEB_SEARCH=true
SEARXNG_URL=https://your-searxng.example
```

Search queries are sent to that SearXNG instance and any upstream search providers it uses. Do not include private information in a web search. Users can also paste a public URL into the Research page for local summarisation. The fetcher pins DNS resolutions to public IP addresses, blocks private/local networks and non-standard ports, validates redirects, and limits downloaded content. Only public HTTP/HTTPS pages are supported.

## Request and document storage limits

The application rejects HTTP request bodies larger than the configured application limit (12 MiB by default) before route parsing. Administrators can change it in Orinoco Settings → Application settings → Capacity & storage; restart Orinoco to apply the new value.
Declared `Content-Length` values are checked immediately; streamed requests
without that header are buffered only up to the configured cap and rejected
when they exceed it. Configure the reverse proxy as well: use an approximately
11 MiB request body limit for the document-upload route and enforce a global
limit for all other routes. Edge enforcement remains important for bandwidth
and connection protection; the application limit is defence in depth.

The chat route also reserves a bounded in-flight slot before building context. By default, one request can use the model while up to eight additional chat requests are admitted; further requests receive HTTP 503 with `Retry-After: 5` instead of waiting in an unbounded in-memory queue. Set **Maximum waiting chat requests** from 0 to 32 in Orinoco's searchable administrator settings to change the additional in-flight allowance. The setting takes effect after restarting Orinoco through Pterodactyl. A value of 0 allows only one chat request at a time. This is process-local and is intended for the initial single-worker VPS; multiple workers need a shared queue/limiter.

The Ollama client also applies a prompt-context budget based on `MODEL_CONTEXT`. It preserves the system instructions and latest request, trims older conversation history and reference material first, and returns HTTP 422 if the system instructions plus current request cannot fit. The estimate reserves 512 output tokens and 64 tokens of formatting overhead and uses a conservative UTF-8 byte heuristic rather than the model's exact tokenizer. The native Ollama `/api/chat` request sets the top-level `think` field to `false` for the default Qwen3 chat path, so the output budget is used for the user-facing answer rather than a separate reasoning trace. This is a chat-style optimisation, not a claim that the model cannot reason internally. The client rejects missing, blank or over-16,000-character final content as a handled `OllamaError` before it reaches conversation persistence; the chat route returns a controlled service error instead of allowing a database validation exception to become an unhandled 500.

Chat submissions are limited to 10 per user per rolling minute by default; adjust **Chat requests per user per minute** from 1 to 120 in Orinoco's searchable administrator settings. The setting takes effect after restarting Orinoco through Pterodactyl. The initial local inference queue remains serial. This in-process throttle
must be supplemented with reverse-proxy request and connection limits and a
shared limiter if multiple web workers or replicas are introduced.

Individual document uploads are limited to 10 MiB. PDF extraction is limited to 100 pages, at most four content streams and 32 MiB of decoded content per page, with an 8 MiB per-stream decompression ceiling and a 200,000-character output cap. Private libraries default
to 20 files and 50 MiB combined per account. The administrator-managed shared
library defaults to 50 files and 200 MiB combined. These quotas are configured in Orinoco Settings → Application settings → Documents and take effect after an Orinoco restart. Byte values are integers. Keep
individual upload size and total library quotas aligned with the VPS's actual
persistent-storage allowance; increasing a quota does not increase disk space.

Quota checks are applied while holding an OS-level document-storage lock.
On the planned single VPS, this lock serialises uploads across application
processes that share the same persistent filesystem. If Orinoco is later
deployed across multiple hosts or a filesystem without reliable shared locking,
verify the filesystem semantics or move quota reservation into a single atomic
database transaction before increasing the replica count.

## Encrypted backups and recovery

The backup CLI creates an AES-256-GCM encrypted `.oribak` file. It includes a
SQLite online-backup snapshot (including committed WAL data), uploaded documents,
the persistent session-signing file when it is file-based, and a manifest with
the selected model name. Large Ollama model weights are excluded so routine
backups remain practical; they can be downloaded again.

Generate the encryption key once:

```bash
python -m orinoco.backups generate-key
```

Store that key in a password manager or other secure location **outside the
VPS**. In a running Orinoco installation, save it under **Settings → Integration
credentials → Encrypted backup key**; it is encrypted using the master deployment
key. The legacy `ORINOCO_BACKUP_KEY` environment variable remains a fallback for
CLI/test environments and existing installations. Losing this key makes encrypted
backups unrecoverable. Never put it in GitHub, a public Egg file or the same backup destination.

Create and verify a backup:

```bash
python -m orinoco.backups create
python -m orinoco.backups verify /home/container/data/backups/orinoco-YYYYMMDDTHHMMSSZ.oribak
```

Configure the S3 endpoint, bucket, region and prefix in **Orinoco Admin → Backups**.
Save the access key ID and secret access key under **Integration credentials**.
The endpoint must use HTTPS. Use a dedicated restricted credential that can write
and inspect objects only in this backup bucket. Do not enable public bucket access.
The old hidden Egg variables remain available as migration fallbacks.

After creating and verifying a local backup, upload it:

```bash
python -m orinoco.backups upload /home/container/data/backups/orinoco-YYYYMMDDTHHMMSSZ.oribak
```

The command uploads only encrypted `.oribak` files, sends no public ACL,
records a SHA-256 checksum as object metadata, checks the remote object size,
then downloads and hashes the stored bytes before reporting success.

The container now runs a supervised daily backup scheduler. It defaults to
03:00 in `TIMEZONE` (Europe/London by default), with 14 days of local backup
retention. Configure `ORINOCO_BACKUP_TIME` in 24-hour `HH:MM` format and
`ORINOCO_BACKUP_RETENTION_DAYS` between 1 and 365 in the Egg. The scheduler
creates a local encrypted backup, optionally uploads and verifies it when an
S3 endpoint is configured, and only then prunes expired local backups. If an
off-site upload fails, it keeps the new local backup and does not prune older
ones. Failures are written to the Pterodactyl console and recorded in
`/home/container/data/backups/.scheduler-status.json`; this file contains
operational status only, not credentials. The scheduler completes at most one successful backup cycle per local
calendar day and catches up after a restart if that day's scheduled time has
already passed. Failed or interrupted attempts are retried after a 15-minute
backoff until a cycle succeeds. Configure an object-storage lifecycle policy separately
if remote retention is required. Keep the encryption key and object-storage
credentials separate from the backup bucket.

For recovery, stop Orinoco first, preserve the current server data, then run:

```bash
python -m orinoco.backups verify /path/to/backup.oribak
python -m orinoco.backups restore /path/to/backup.oribak --confirm
```

Restore refuses to run without `--confirm`, validates the encrypted archive
and SQLite database before replacing data, and leaves `.pre-restore` recovery copies of the database, document directory
and file-based session secret when those items existed before restore. Keep the process stopped throughout restore.
If `ORINOCO_SECRET_KEY` is supplied through the environment, preserve that
secret separately; the backup cannot read it back from the process environment.
After restore, check `/healthz`, `/readyz`, sign-in, conversations and documents.

## Run tests

```bash
python -m pip install --require-hashes -r requirements-dev.lock
python -m pytest
node --check orinoco/static/app.js
pip-audit -r requirements.lock
```

## Build the container image

```bash
docker build -f docker/Dockerfile -t orinoco:dev .
```

The image uses a non-root `container` account and the `/home/container` working directory expected by Pterodactyl. Pterodactyl supplies a `STARTUP` environment variable to the entrypoint, which expands simple `{{VARIABLE}}` placeholders without evaluating them through a shell.

## Current limitations

- Conversation editing/deletion, pagination and streaming.
- OCR and advanced semantic document search.
- Discord and voice integrations.
- Remote object-storage retention/lifecycle policy and restore-from-remote convenience; safe application updates and rollback; production deployment.

Do not expose this development scaffold as a public assistant service.
