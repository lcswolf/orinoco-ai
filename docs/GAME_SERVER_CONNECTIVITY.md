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
| Minecraft Java | Server List Ping; Source RCON | Public status first, then approved read-only console queries | Bounded offline status-response parser added; network transport not implemented; RCON framing foundation in progress |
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

The initial Java Server List Ping response parser validates VarInt framing, packet IDs, JSON length and player-count consistency. It returns only online/max player counts and a bounded version string. Server MOTD text, sample player names, favicon data and other provider-controlled fields are discarded. The current parser is offline-only: it opens no sockets and does not resolve hostnames. A separately reviewed transport must enforce operator-approved endpoints, DNS/IP safety, timeouts, response limits and rate limits before any live query is enabled.
