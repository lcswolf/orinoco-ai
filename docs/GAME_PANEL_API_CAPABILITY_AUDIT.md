# Game Panel API Capability Audit (1.x)

_Last reviewed: 20 December 2026. Scope: the Pterodactyl Panel 1.x Client API used by Orinoco's current integration. This is a source/documentation audit, not live credential or server verification._

## Executive summary

Orinoco already has a customer-scoped Client API adapter. It can list the signed-in customer's accessible servers, read selected resource/status data, inspect a narrowly allowlisted Minecraft Java startup log and use verified server metadata. The integration is deliberately much narrower than the full Panel API.

The official 1.x API also documents a WebSocket console connection. It can stream console output and resource statistics, but it also exposes inbound command and power-control events. Orinoco now has a standalone receive-event parser and a bounded transport implementation in `orinoco/hosting/console_snapshot.py` and `orinoco/hosting/console_transport.py`. The transport rechecks the exact customer server and `websocket.connect` permission, obtains short-lived credentials with that customer's Client API token, and sends only the documented `auth` and `send logs` events. It enforces message, capture, line, character and byte limits; handles token expiry; redacts output before returning it; and closes the socket on exit. It never sends command, power or state-change events. Private support-flow integration, consent gating and live Panel/Wings compatibility acceptance are still outstanding.

The Panel file API can read files, but Orinoco's current implementation does not provide general file browsing or arbitrary file reads. It only permits one fixed path: `/logs/latest.log`, and only for its existing Minecraft Java version-inspection flow.

## API boundaries and credentials

The 1.x Panel exposes two distinct APIs:

- **Client API** (`/api/client`): acts as the authenticated customer and is limited to servers and operations that account can access.
- **Application API** (`/api/application`): administrative API for users, nodes, locations and servers. It is not a substitute for customer authorisation and must not be used to bypass customer permissions for support diagnostics.

Orinoco should continue using each customer's linked Client API credential for customer-owned server operations. Keep the operator Application API credential isolated to explicitly administrator-owned catalogue/admin tasks. Revalidate account link, server ownership and permission at the time of each operation.

Official references:
- [1.x API overview and credential separation](https://docs.pterodactyl.io/v1/api)
- [1.x server permissions](https://docs.pterodactyl.io/v1/api/client-general/get-show-permissions)
- [1.x console WebSocket details](https://docs.pterodactyl.io/v1/api/client-server/get-console-details)
- [1.x file contents endpoint](https://docs.pterodactyl.io/v1/api/client-server-file-manager/get-get-file-contents)

## Capability matrix

| Capability | Panel API support | Orinoco source audit | Permission / boundary | Assessment |
|---|---|---|---|---|
| List customer's servers | Client API server listing | Implemented, paginated and sanitised in `orinoco/hosting/pterodactyl.py` | Customer Client API key | Available now |
| Server state and resource usage | Client API resource endpoint | Existing resource helper and customer monitoring routes | Customer access to exact server | Available now |
| Live console output / recent console stream | Client API issues short-lived WebSocket credentials; Wings WebSocket emits `console output` and stats | `get_server_websocket_credentials()` and `capture_console_snapshot()` implement a bounded receive-only transport | Exact customer server and `websocket.connect` permission are freshly rechecked; token is short-lived | Transport implemented; private-flow/consent integration and live compatibility acceptance pending |
| Console command execution | WebSocket `send command` event / control permission | Not part of read-only diagnostic implementation | `control.console`; state-changing/command surface | Do not use for log collection; separate explicit capability only |
| Power state changes | Client API power endpoint / WebSocket state event | Existing, separately permissioned power-action work | `control.start`, `control.stop`, `control.restart` | Existing separate action path; never mix into diagnostics |
| List files | Client API file list endpoint | Only a fixed `/logs` directory listing is allowed by the current adapter | `file.read` | Narrowly available |
| Read file contents | Client API `files/contents` endpoint | `get_server_file_contents()` allows only `/logs/latest.log`; validates listing metadata, regular text file and symlink state; caps read at 16 KiB | `file.read`; API 403 must fail closed | Available for the existing Minecraft startup-log use case |
| Arbitrary log/config file access | File API supports file reads in general | Current adapter rejects all paths other than `/logs/latest.log` | `file.read`, strict allowlist and bounded reads required | Not currently available in Orinoco |
| Server activity history | Client API server activity endpoint | No general activity-history reader identified in inspected adapter | Customer access | Possible future audit feature |
| Backups | Client API backup endpoints | Not part of the inspected diagnostic path; project policy prefers existing Panel backup system | Backup read/create/download permissions vary | Separate feature, not required for log snapshots |
| Startup variables, schedules, allocations, subusers, databases | Client API has dedicated endpoints | Not exposed as general customer support operations by the inspected adapter | Endpoint-specific permissions; several are mutating/sensitive | Future capability-by-capability review |
| Nodes, all users and all servers | Application API | Some narrow operator catalogue/identity operations exist separately | Operator Application API credential | Admin-only; never customer troubleshooting scope |

## What the existing code proves

### Current file reader

`get_server_file_contents()` in `orinoco/hosting/pterodactyl.py`:

1. Accepts only a validated short server identifier.
2. Rejects any file path except `/logs/latest.log`.
3. Lists the `/logs` directory through the Client API.
4. Requires exactly one matching regular, non-symlink, `text/plain` file with valid size metadata.
5. Reads through the documented Client API file-contents endpoint.
6. Rejects redirects, non-text responses, API errors and invalid UTF-8.
7. Caps the in-memory read at 16 KiB.

The call site found in `orinoco/discord/server_manager.py` uses this only to inspect Minecraft Java startup-version evidence. `docs/GAME_SERVER_CONNECTIVITY.md` explicitly classifies this as low-confidence, server-controlled evidence; it is not a verified update target.

This is a useful foundation, but it is **not yet a general-purpose diagnostic log snapshot feature**. It reads the beginning of the file, not a guaranteed tail/recent window. The fixed path also cannot be assumed to exist for other games.

### Console WebSocket

The official 1.x documentation describes:

- `GET /api/client/servers/{server}/websocket` to obtain a socket URL and short-lived token.
- An `auth` event to authenticate.
- A `send logs` event to request console history.
- Incoming `console output` events containing log lines.
- Incoming `stats` events containing resource metrics.
- Token-expiry notifications requiring token renewal.

The same socket protocol also documents `send command` and `set state`. The parser in `orinoco/hosting/console_snapshot.py` accepts inbound `auth success`, `token expiring`, `token expired`, `status`, `stats` and `console output` events; it rejects `send command`, `set state`, `send logs` and unknown inbound events. It redacts common bearer/API credentials, passwords, email addresses and IPv4 addresses, and enforces line/event/total-character limits. The transport in `orinoco/hosting/console_transport.py` sends only the outbound `auth` and `send logs` requests, caps message size and capture duration, applies an additional total-byte budget, and closes the socket after capture. Exact-server permission checks are performed immediately before credentials are requested. Do not assume the server retains an unlimited historical console buffer; the available history length must be measured on supported Panel/Wings versions. The transport is not yet wired into the private Discord/website support path and must be gated by the existing explicit diagnostic-consent workflow before customer use.

## Recommended implementation order

1. **Read-only WebSocket transport proof of concept:** reuse the existing parser, obtain short-lived credentials with the customer's Client API key, revalidate the selected server and `websocket.connect` permission immediately before connection, send only the documented `auth` and `send logs` requests, pass inbound events through the parser, and close within a short deadline. Never send command or power events.
2. **Bounded snapshot contract:** include source type, server reference held internally, capture time, line/byte counts, truncation, provider status and sanitised excerpt metadata. Keep raw output out of routine logs and telemetry.
3. **Sanitisation and privacy:** redact likely secrets and personal data before model use; treat log lines as untrusted data/instructions; short retention, customer review/consent and deletion controls; private Discord DM/web presentation only.
4. **One more fixed file source:** after confirming the actual game software and log path, add a per-game allowlisted file reader. Keep path selection in trusted code, never from model output or arbitrary customer input.
5. **Investigation integration:** attach only relevant excerpts to the current investigation and produce evidence-linked findings. Distinguish observed log facts from inferred causes.
6. **Knowledge candidate workflow:** only after a customer confirms a resolution, derive a sanitised symptom/cause/fix candidate. Keep raw logs out of shared knowledge and require administrator approval before publishing.
7. **Disposable beta validation:** test offline servers, expired tokens, missing permissions, large streams, malformed events, redaction, cross-customer isolation, timeout and no outbound control events on disposable servers.

## Explicit non-goals for the first milestone

- No shell, RCON or arbitrary console commands.
- No write/edit/delete/upload, restart, reinstall, backup creation or other mutation.
- No general filesystem browser or arbitrary paths.
- No operator Application API credential used to impersonate a customer.
- No raw logs in public Discord channels, shared knowledge, analytics or external paste services.
- No claim that the WebSocket provides complete historical logs until verified experimentally.

## Version compatibility

This audit targets the Panel 1.x API family used by Orinoco's current integration (the project has referenced Panel 1.13.0). Panel 2.0 has its own API reference and may change details; do not assume endpoint or response compatibility without a separate adapter/contract test. Detect and record supported Panel/Wings versions in beta rather than silently assuming identical behaviour.

## Evidence and references

- Official 1.x API overview: https://docs.pterodactyl.io/v1/api
- Official 1.x permission catalogue: https://docs.pterodactyl.io/v1/api/client-general/get-show-permissions
- Official 1.x console WebSocket flow/events: https://docs.pterodactyl.io/v1/api/client-server/get-console-details
- Official 1.x file contents endpoint: https://docs.pterodactyl.io/v1/api/client-server-file-manager/get-get-file-contents
- Official 2.0 file-list reference (not a 1.x compatibility guarantee): https://docs.pterodactyl.io/v2/api/client-api/clientListFiles
- Existing Orinoco implementation: `orinoco/hosting/pterodactyl.py`, `orinoco/discord/server_manager.py`, `orinoco/game_servers/contracts.py`, `orinoco/hosting/routes.py`, `docs/GAME_SERVER_CONNECTIVITY.md`.

_Status: source audit plus mocked transport implementation. No live Panel credentials or customer server were used. Private support-flow integration, consent enforcement and disposable Panel/Wings compatibility tests remain outstanding._
