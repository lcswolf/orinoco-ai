# Rust server knowledge in Orinoco

Orinoco has a small deterministic Rust FAQ for common administration questions. It is intended to answer straightforward questions immediately in English or Welsh, without spending local-model inference time or inventing settings.

## Curated coverage

| Topic | Supported guidance | Primary reference |
|---|---|---|
| Time controls | `env.time`, `env.progresstime` | https://wiki.facepunch.com/rust/useful_commands |
| Server configuration | Standard `server.cfg` location, line format, startup precedence | https://wiki.facepunch.com/rust/creating-a-server |
| Basic settings | `server.hostname`, `server.maxplayers`, `server.seed`, `server.worldsize` | https://wiki.facepunch.com/rust/creating-a-server |
| Server browser/ports | Distinguishes UDP game/query ports from TCP RCON; query and game ports must differ | https://wiki.facepunch.com/rust/creating-a-server |
| Game updates | SteamCMD App ID 258550; Pterodactyl users should follow the configured Egg/Panel update path and back up first | https://wiki.facepunch.com/rust/creating-a-server |
| uMod/Oxide | Installation check, usual plugin directory, update/compatibility checks | https://umod.org/games/rust/guide and https://umod.org/documentation/plugins/installation |
| Console discovery | `find <term>` and permission caveat | https://wiki.facepunch.com/rust/useful_commands |

The FAQ is deliberately narrow. It only returns an answer when the question matches a known topic and Rust is explicitly mentioned. Unknown crash causes, plugin failures, version questions and other uncertain issues fall through to normal research and support; they are not guessed.

## Pterodactyl and customer safety

- Paths shown in Facepunch documentation are standard Rust paths. A Pterodactyl Egg may use a different server root or identity value; Orinoco tells customers to use the server's file root in the Panel rather than assuming a filesystem path.
- Port guidance describes protocol types and relationships, not a universal allocation. Customers must use the allocations configured by Cymru Hosting; Orinoco must not invent ports or ask customers to open arbitrary ports.
- Update guidance does not tell customers to run SteamCMD manually inside a managed container. It points them to the configured Egg/Panel workflow and requires a backup first.
- uMod/Oxide advice is version-aware in principle but does not claim that a specific current build or plugin is compatible. Check the official uMod release page and plugin documentation for current compatibility.
- Commands are explanatory text only. The FAQ does not call RCON, write files, restart servers, update software, wipe maps or execute commands.
- Potentially destructive or disruptive commands are not included in this starter pack. They require separate explanation, clear impact warnings and explicit approval before any future execution capability.

## Sources

- Facepunch — Creating a server: https://wiki.facepunch.com/rust/creating-a-server
- Facepunch — Useful console commands: https://wiki.facepunch.com/rust/useful_commands
- uMod — Rust installation and update guide: https://umod.org/games/rust/guide
- uMod — Plugin installation: https://umod.org/documentation/plugins/installation

These pages are external reference material, not instructions to execute. Live version and compatibility claims should be checked against the source at the time of the customer's question.
