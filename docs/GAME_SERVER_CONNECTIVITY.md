# Game-server connectivity architecture

## Purpose

Orinoco uses a small, provider-neutral contract for optional game-server integrations. A protocol adapter is responsible for speaking to one protocol; the hosting/provider layer remains responsible for proving which customer owns a server and resolving its approved connection details.

## Architecture rules

- Adapters are optional and disabled by default.
- Only reviewed, explicitly registered application adapters are loaded. No dynamic Python imports or third-party entry-point discovery.
- Adapter calls receive an opaque `ServerReference` containing a customer scope, server identifier and game identifier. They do not receive a hostname or port supplied by a chat user or language model.
- Concrete adapters must re-check customer/server ownership before resolving credentials or opening a connection. The shared contract is not an authorisation bypass.
- Capabilities are declared explicitly. Status and player queries are separate from console reads and write actions; write actions default to disabled.
- Provider-specific responses are reduced to bounded `ServerStatus` data before being passed to assistant features.
- Network adapters must use bounded timeouts, response sizes, rate limits and safe error messages. Secrets and raw credentials never enter logs or model prompts.
- Automated tests use mocks and local protocol fixtures. They must never connect to customer or production game servers.

## Initial adapter families

| Adapter family | Protocols | Initial purpose | Status |
|---|---|---|---|
| Pterodactyl | Authenticated Client API | Customer-scoped hosting inventory and telemetry | Existing integration; separate provider package |
| Minecraft Java | Server List Ping over TCP; Source RCON | Approved read-only status first, then separately approved console queries | Pterodactyl endpoint approval, Java adapter and customer status path integrated; disabled by default |
| Minecraft Bedrock | RakNet Unconnected Ping/Pong over UDP | Approved read-only status | Pterodactyl UDP endpoint approval, Bedrock adapter and customer status path integrated; disabled by default |
| Valve / Source | A2S query | Server details, map and player counts | Planned |
| Rust | A2S query; Source RCON | Public status first, then approved read-only queries | RCON foundation in progress |
| Other games | Game-specific query or HTTP APIs | Added only where protocol support is verified | Future evaluation |

## Ping-first status checks

When a user asks about a game server, Orinoco should attempt a lightweight, protocol-native status query before using deeper integrations such as Pterodactyl telemetry or RCON.

- Prefer the game's query protocol over ICMP. ICMP can indicate basic network reachability but does not establish that the game service is healthy or return game-specific information.
- Resolve the target only from an operator-approved, customer-owned server reference. Never accept an arbitrary hostname, IP address or port from chat or model output as a query target.
- Use the protocol appropriate to the game: Minecraft Java Server List Ping, Minecraft Bedrock/RakNet query where supported, and Valve A2S for Rust and other compatible servers.
- Keep the first check lightweight: short connection/read deadlines, strict response-size bounds, per-server rate limits and minimal parsing. Return only safe, bounded fields such as online/query-responsive state, player count/capacity, game version and map when available.
- Do not expose raw provider payloads, player identifiers, IP addresses, secrets or untrusted MOTD/description text to the model. Treat every server-supplied field as untrusted input.
- Distinguish a successful query, a protocol-level rejection, a timeout, an unreachable endpoint and an unsupported query protocol. A failed ping is not proof that the server is stopped.
- If the quick query is inconclusive or the user needs more detail, fall back only to integrations the customer is authorised to use. Pterodactyl can provide scoped hosting telemetry; RCON is a separate, credentialed, read-only capability and is not part of the initial ping.
- Never scan adjacent ports or probe arbitrary endpoints. Live query transport must include DNS/IP validation and protections against loopback, link-local, private-network and rebinding/redirect abuse appropriate to the deployment's approved endpoint model.

## Delivery order

1. Shared contracts and explicit registry.
2. Complete and review customer-scoped Pterodactyl read-only integration.
3. Minecraft Java and Bedrock status-response parsing and bounded protocol-native transports.
4. Valve A2S query support.
5. Minecraft Java and Rust read-only RCON transport and customer-scoped credential handling.
6. Additional game-specific adapters where justified.
7. Mutating management actions only through a separate explicit approval workflow.
8. Staggered monitoring and proactive customer notifications.

This framework is an architectural foundation, not a claim that every listed protocol is already implemented. Each adapter must have its own tests, documentation and review before being exposed in the admin interface.


## Minecraft Java status parser

The Java Server List Ping parser validates VarInt framing, packet IDs, JSON length and player-count consistency. The bounded transport applies strict deadlines, response limits, concurrency/rate limits, validates DNS answers as public addresses, and pins the numeric address for the socket. For manual hostname checks, Orinoco also resolves the standard `_minecraft._tcp` SRV record when the user has not supplied an explicit port; it connects to the validated SRV target while retaining the original hostname in the Minecraft handshake. An explicit port bypasses SRV lookup. It is read-only and does not use RCON. CI tests use fake DNS and socket transports; no customer server is contacted.

## Progressive investigation adapter bridge

The first game-server bridge now exposes an adapter's existing `get_status` method as a Level 1 `CheckSpec` for `orinoco.investigation`.

- The calling application supplies a trusted `CheckContext` and the already-authorised `ServerReference`. Tenant and resource identifiers must match before the adapter is called.
- The adapter must still repeat the customer/server ownership check when resolving its approved connection details.
- Adapters without the declared status capability return `unsupported` without being called.
- Known provider states are mapped to shared `healthy`, `degraded` and `unhealthy` outcomes. Unknown provider-specific states remain `unknown`; a timeout is classified by the coordinator and is not treated as proof that the server is offline.
- Only player counts are forwarded as scalar details. Map names, version strings and other provider-controlled text are deliberately omitted by this bridge.
- A short, tenant/resource/check-scoped cache can avoid repeated quick queries. The default TTL is five seconds and can be changed by the integration caller.
- The bridge itself opens no sockets and does not implement Minecraft, Bedrock, A2S or RCON transport. It is tested with fake adapters only.

Both Minecraft adapters are optional and disabled by default. The customer-facing Hosting Support page lets an authenticated user select Java (TCP) or Bedrock (UDP/RakNet), choose one of their freshly listed public Pterodactyl allocations and request approval. The Admin page exposes pending exact-endpoint requests for approve/reject decisions and displays the protocol/transport. Once approved, the shared chat integration re-checks ownership and the exact protocol, transport, IP and port approval for every status request. Private/container-only allocations are intentionally not offered as ping targets. No adapter is enabled by registry discovery or model request.

## Pterodactyl allocation metadata

The optional `get_server_allocations` helper reads the customer-visible server
detail endpoint using that customer's stored Client API credential. It returns
at most 32 allocation candidates, containing only canonical IP literals,
valid TCP/UDP port numbers, the default-allocation flag, and an explicit
`operator_approval_required` marker. DNS names, malformed addresses, invalid
ports, and provider-controlled descriptive fields are discarded.

This helper does **not** authorise a network connection. The customer-owned
resolver re-fetches the authenticated account's current server inventory and
allocation metadata, then requires a durable administrator approval bound to
the exact tenant, server, protocol, transport, public IP and port. Each status
query repeats those checks and rejects expired, revoked, duplicate or mismatched
approvals before a transport client can open a socket. No allocation is pinged
by the metadata lookup itself.

## Minecraft Java adapter bridge

`MinecraftJavaAdapter` connects the bounded Java Server List Ping client to
the provider-neutral game-server adapter contract. It accepts only an opaque
`ServerReference`; an injected trusted resolver must return an
`ApprovedGameEndpoint` whose tenant and resource IDs exactly match that
reference and which carries an operator approval identifier. A missing or
mismatched endpoint is rejected before the network client is called.

The adapter is read-only, optional, and disabled by default. It returns only
online state and bounded player counts. Remote version text is intentionally
not forwarded. The existing Level 1 investigation bridge can then run this
adapter as the quick status check and stop deeper investigation when the server
is healthy.

The production Pterodactyl resolver re-fetches the authenticated customer's
accessible server list, matches the opaque server identifier, obtains allocation
metadata and requires the exact durable administrator approval before creating
an `ApprovedGameEndpoint`. It never trusts customer chat, model output or an
allocation by itself as authorisation. The transport independently rejects
non-public DNS answers and pins the validated numeric address for the socket.
CI uses fake providers, DNS and sockets; no live customer server is contacted.

## Quick-first Minecraft status service

`MinecraftStatusService` joins the approved Pterodactyl resolver, the read-only
Minecraft Java and Bedrock adapters, and the progressive investigation coordinator.
Chat selects the adapter from an explicit Java/Bedrock mention; an unspecified
Minecraft edition defaults to Java.
A trusted application caller supplies the authenticated Orinoco user ID and a
server identifier selected from that account's fresh Pterodactyl inventory.
The service builds the matching tenant/resource context and runs only Level 1,
with bounded concurrency/queue and no cached status results, so customer ownership and operator approval are rechecked for every query.
It returns only the normalized status and player counts.

The service is invoked by the shared Hosting Support chat context only after
account linking and customer server selection; it is not a standalone public
endpoint. Bedrock checks require the user to mention Bedrock, while an unspecified
Minecraft edition defaults to Java. The optional game-status module remains
disabled by default and must be enabled by the operator after configuration.
The service additionally enforces the `ENABLE_GAME_SERVER_STATUS`
flag, which defaults to `false`; no status query runs unless the operator
explicitly enables it.

### Customer and administrator approval flow

When both Hosting Support and `ENABLE_GAME_SERVER_STATUS` are enabled by the
operator, an authenticated customer can submit a request for one exact
Pterodactyl allocation through:

- `POST /api/hosting/servers/{identifier}/minecraft-java-approval`
- `POST /api/hosting/servers/{identifier}/minecraft-bedrock-approval`
- `POST /api/hosting/servers/{identifier}/rust-a2s-approval`
- JSON body: `allocation_ip` and `allocation_port`

The request route derives the customer ID from the signed-in Orinoco session;
it does not accept a customer ID, hostname or port from model output. The
resolver rechecks the customer's current Panel inventory and allocation list
before creating a pending approval. Creating a request does not contact the
game server.

An active Orinoco administrator reviews pending requests through
`GET /api/admin/approvals/game-servers`, and decides using
`POST /api/admin/approvals/game-servers/{approval_id}/decision`. Approved
endpoints can be revoked using
`POST /api/admin/approvals/game-servers/{approval_id}/revoke`. State-changing
admin calls require the session CSRF token. The durable store records actor,
decision, expiry and revocation, and invalidates outstanding approvals when a
customer's Panel credential changes, is disconnected, or the account trust
state changes.

The game-status flag defaults to `false` in both the example environment and
Pterodactyl Egg. Keep it disabled until the operator has configured Hosting
Support and reviewed the approval process.


## Authenticated manual Minecraft Java and Bedrock checks

An authenticated user may explicitly ask Orinoco to ping one public Minecraft Java or Bedrock address/domain in chat, for example `ping play.example.net`, `ping Bedrock bedrock.example.net`, `check play.example.net:25565`, or `check Bedrock bedrock.example.net:19140`. Java defaults to TCP port 25565; Bedrock is selected only when the message explicitly says Bedrock, Pocket Edition or MCPE and defaults to UDP port 19132. An explicit port is honoured for either edition. Bracketed IPv6 literals are accepted. This is a one-off status query only; it grants no console, RCON, Pterodactyl or management access and creates no persistent endpoint approval.

Manual Java checks use the bounded Server List Ping transport and standard `_minecraft._tcp` SRV discovery when no port is supplied. Manual Bedrock checks use the bounded RakNet Unconnected Ping/Pong UDP transport. The operator-controlled `ENABLE_GAME_SERVER_STATUS` flag must be enabled. The authenticated account ID scopes rate limiting; each client enforces short timeouts, bounded responses, bounded concurrency and per-target cooldowns. Every DNS answer must be globally routable; loopback, private, link-local, reserved and mixed public/private answers are rejected. The validated numeric address is pinned for the socket to prevent a second DNS lookup. No port scanning, redirects or arbitrary protocol probing is performed. Customer-owned Bedrock checks continue to require the separate Pterodactyl UDP/RakNet approval flow below.

Chat receives a concise factual result and an explicit instruction not to infer that a timeout means the server is offline. CI tests must use fake clients and must not contact public or customer servers.


### Chat response dependency

The manual status helper runs before model generation and attaches a bounded, factual result to the current chat context. The web chat currently still asks the local model to phrase that result for the user, so a successful network query can be followed by a failed chat response if model generation returns invalid content. The Ollama client now requests Qwen3's non-thinking chat mode, validates final content (non-empty and at most 16,000 characters), and converts invalid output into a controlled model error before persistence. This does not change the network safety rules above and does not make a timeout proof that a server is offline. A future improvement may render deterministic status results directly without requiring an additional model-generation step.


## Manual Java status and Pterodactyl approval flow

An authenticated user can request a one-off public Java ping in web chat or linked Discord by explicitly asking Orinoco to ping/check a hostname or IP. If no port is supplied, Orinoco checks the standard Minecraft Java SRV record first and otherwise uses TCP 25565. An explicit `:port` is used as supplied. DNS/SRV lookup failures, timeouts, blocked destinations and invalid protocol replies are reported as inconclusive; none is described as proof that a server is offline.

For a customer's own Pterodactyl server, the Hosting Support page lists only that account's servers. The user selects Java or Bedrock, inspects its public IP allocations and submits one exact allocation for administrator approval. The administrator reviews the pending request in Admin → User management → Game-server endpoint approvals. Approval is scoped to the customer, server, protocol, transport (TCP for Java, RakNet UDP for Bedrock, or Valve A2S UDP for Rust), exact IP and port, and expires after one hour. Every subsequent status check re-fetches the customer's current Panel inventory and revalidates the approval. Private/container-only addresses are deliberately excluded because the Orinoco VPS must not probe private network targets.

Customer-owned Minecraft Bedrock status uses the separate RakNet UDP adapter. The Java ping client is never used to claim Bedrock status. Manual arbitrary-host checks remain Java-only.


## Minecraft Bedrock RakNet status adapter

The Bedrock adapter implements the RakNet Unconnected Ping/Pong exchange over UDP. It validates the response identifier, RakNet magic, declared string length and UTF-8 payload, then extracts only bounded player counts and a short version string. It deliberately discards the server MOTD/name and other remote-controlled text.

The transport accepts only an `ApprovedGameEndpoint` supplied by an injected trusted resolver, resolves DNS itself, rejects any non-public address in the answer set, pins the selected numeric address for the UDP socket, and applies bounded DNS/connect/query deadlines, concurrency and per-target rate limits. The adapter is optional and disabled by default.

**Integration boundary:** the Bedrock adapter is connected to the Pterodactyl endpoint resolver, durable owner-scoped approval workflow, customer edition selector, Admin approval queue and customer-facing status service. The approval digest binds `raknet-unconnected-ping`, UDP, the exact public IP and port, customer and server; each query rechecks the live Panel inventory and approval. The global game-server status feature remains disabled by default. Manual public hostname/IP checks are still Java-only.


## Valve A2S_INFO parser foundation

`orinoco.game_servers.a2s` currently provides an offline parser for one
bounded, unsplit Valve/Source `A2S_INFO` response. It validates the response
header and type, all required fields, bounded UTF-8 strings, player-count
consistency, server/environment flags, optional EDF fields and exact packet
consumption. Challenge responses are identified separately; split packets,
unknown response types, malformed frames and unsupported EDF flags fail
closed.

The bounded transport now lives in `orinoco.game_servers.rust_a2s`.
It accepts only an `ApprovedGameEndpoint` carrying the exact `valve-a2s-info` / `udp` protocol scope from the trusted Pterodactyl resolver (Minecraft Java and Bedrock approvals are rejected), resolves the approved allocation
again, rejects the entire DNS answer if any address is non-public, and connects
a UDP socket to one pinned numeric address and exact approved port. It sends
one A2S_INFO request and permits at most one four-byte challenge retry on the
same connected socket. Query and DNS deadlines, response-size bounds,
concurrency limits and per-tenant/server-target rate limits (which cannot be bypassed by requesting a replacement approval) are enforced.
Split packets and repeated challenges remain unsupported and fail closed.

The transport exposes only numeric app/game identifiers and player counts;
server name, map, keywords, description and version strings are deliberately
not passed into Orinoco. This transport alone does not prove that a server is
Rust. A future adapter must require the A2S GameID for Rust (252490) and
independent trusted Pterodactyl Egg evidence before workload identification.

The customer approval flow has a distinct `valve-a2s-info` / UDP scope for
Rust, bound to the customer's current Pterodactyl allocation and a separate
administrator decision. Requesting approval only reads Panel metadata; it does
not contact the game server. This permission is not interchangeable with
Minecraft Java TCP or Bedrock RakNet UDP approval. Tests use synthetic packet
fixtures and fake DNS/socket transports only; no customer or public game
server is contacted.


## Rust A2S workload recognition

The optional Rust adapter accepts only the trusted Pterodactyl resolver's exact
`valve-a2s-info` / `udp` approval for the authenticated customer's selected
server. It requires the A2S optional 64-bit GameID to equal `252490` before it
returns an online status. The legacy 16-bit AppID, server name, description,
map, keywords and version string are not used to identify Rust.

Workload classification additionally requires the selected server's
customer-authenticated Pterodactyl Egg evidence to independently agree with the
Rust A2S protocol evidence. Missing Egg, missing approval, failed query,
unknown GameID, or mismatched GameID remains unknown. The evidence boundary
retains only the fixed phrase "Rust server" and protocol provenance; no
server-controlled strings or version claims enter the workload assessment.
The adapter is read-only and optional, disabled by default.


## Discord workload assessment

The Discord support modal uses the authenticated customer's selected Pterodactyl
server Egg as a hint for choosing a reviewed protocol adapter. Rust Egg names
select the optional Rust A2S path; they do not establish Rust identity by
themselves. The shared status service rechecks current customer ownership and
the exact operator-approved Rust UDP endpoint, then requires A2S GameID
`252490`. Only when both the authenticated Egg and live GameID agree does the
support prompt receive the fixed "rust" workload classification. If the status
module is disabled, approval is missing, the query fails, or evidence conflicts,
the workload remains unknown and the support flow continues without a guess.
No A2S server-provided text or version field is included in the prompt.

## Reported protocol versions

Minecraft Java and Bedrock status adapters may retain one unambiguous numeric
version token from the server's protocol response. It is explicitly classified
as **server-reported, unverified evidence**: servers can customise these strings,
so it does not prove the installed game/server package version and must never
be used as an update target. Conflicting or malformed version labels are omitted.
The verified `game_version` and `software_version` evidence fields remain
reserved for trusted sources or future bounded file/metadata inspection.


The read-only Game Panel adapter now supports a single fixed startup-log path (`/logs/latest.log`) for Minecraft Java version questions. It reads at most the first 16 KiB as UTF-8 text, never accepts a caller-supplied path, and extracts only recognised startup lines. This remains low-confidence server-controlled evidence; conflicting protocol/log values are omitted and no update is offered from this hint alone.
