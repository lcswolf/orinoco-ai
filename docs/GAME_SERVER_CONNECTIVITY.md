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
| Minecraft Java | Server List Ping; Source RCON | Public status first, then approved read-only console queries | Bounded offline parser and read-only status transport/adapter implemented; provider resolver and production wiring remain; RCON framing foundation in progress |
| Minecraft Bedrock | RakNet-based discovery/query | Server status and player counts | Planned |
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
3. Minecraft Java status-response parsing, then bounded network transport and Bedrock discovery.
4. Valve A2S query support.
5. Minecraft Java and Rust read-only RCON transport and customer-scoped credential handling.
6. Additional game-specific adapters where justified.
7. Mutating management actions only through a separate explicit approval workflow.
8. Staggered monitoring and proactive customer notifications.

This framework is an architectural foundation, not a claim that every listed protocol is already implemented. Each adapter must have its own tests, documentation and review before being exposed in the admin interface.


## Minecraft Java status parser

The Java Server List Ping response parser validates VarInt framing, packet IDs, JSON length and player-count consistency. It returns only online/max player counts and a bounded version string. Server MOTD text, sample player names, favicon data and other provider-controlled fields are discarded. The parser itself remains pure and offline; the separately implemented network transport is described below.

## Progressive investigation adapter bridge

The first game-server bridge now exposes an adapter's existing `get_status` method as a Level 1 `CheckSpec` for `orinoco.investigation`.

- The calling application supplies a trusted `CheckContext` and the already-authorised `ServerReference`. Tenant and resource identifiers must match before the adapter is called.
- The adapter must still repeat the customer/server ownership check when resolving its approved connection details.
- Adapters without the declared status capability return `unsupported` without being called.
- Known provider states are mapped to shared `healthy`, `degraded` and `unhealthy` outcomes. Unknown provider-specific states remain `unknown`; a timeout is classified by the coordinator and is not treated as proof that the server is offline.
- Only player counts are forwarded as scalar details. Map names, version strings and other provider-controlled text are deliberately omitted by this bridge.
- A short, tenant/resource/check-scoped cache can avoid repeated quick queries. The default TTL is five seconds and can be changed by the integration caller.
- The bridge itself opens no sockets and does not implement Minecraft, Bedrock, A2S or RCON transport. It is tested with fake adapters only.

This is the first integration seam, not a live game-server adapter. A reviewed network transport still needs approved endpoint resolution, DNS/IP and rebinding protections, bounded connect/read deadlines, response limits, per-target and per-tenant rate limits, cancellation-safe cleanup and audit events before it can be enabled.


## Minecraft Java status transport

A bounded, read-only Minecraft Java Server List Ping client and optional adapter are now implemented.

- `MinecraftJavaQueryAdapter` accepts an opaque `ServerReference` and asks an injected provider resolver for an `ApprovedGameEndpoint`. The resolver must check customer ownership and operator approval on every call; the adapter verifies tenant and resource scope again before network activity.
- The endpoint is a bare hostname and port plus tenant/resource scope and a non-empty approval reference. Chat or model output must never construct it.
- DNS is resolved once. Every returned address must be globally routable; mixed public/private answers are rejected. The socket connects to the selected numeric IP rather than resolving the hostname again, reducing DNS-rebinding risk.
- The client rejects loopback, private, link-local, multicast, reserved and other non-global destinations through Python's IP address classification. Deployments that intentionally use private game networks will need a separate, explicitly trusted network policy rather than weakening this public-endpoint guard.
- The client sends only the handshake and status-request packets. It performs no login, authentication, RCON, console access, player-list request or write action.
- Connect timeout defaults to one second; the complete query deadline defaults to 2.5 seconds; response frames are capped at 64 KiB; concurrent queries are capped at eight per client; the shared investigation coordinator supplies the bounded admission queue for waiting work; and each approved target is limited to one query per second by default.
- DNS answers are validated before connecting, and the numeric address is pinned for that connection. Provider error text is replaced with generic errors. The adapter forwards only player counts and a query-responsive state; MOTD, sample player names, version text and other server-controlled strings are not exposed.
- A valid response means the Java status protocol answered; it does not prove every gameplay function is healthy. Timeout, unreachable and rate-limited results remain distinct.
- The adapter is optional and disabled by default. It is not automatically registered, and no customer endpoint or live server is contacted by tests.

The rate limiter and concurrency cap are process-local. The adapter should be invoked through the shared coordinator, which supplies a bounded admission queue; direct callers must provide equivalent queue limits. A multi-worker deployment must add shared per-tenant/per-target rate limiting and admission control before exposing this adapter broadly. Operator approval storage, audit events, resolver implementation and production configuration wiring are also integration responsibilities. Tests use fake DNS answers, fake streams and fake provider resolvers only.
