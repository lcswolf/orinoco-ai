# Rust server knowledge in Orinoco

Orinoco has a small deterministic Rust FAQ for common administration questions. It is intended to answer straightforward questions immediately in English or Welsh, without spending local-model inference time or inventing settings.

## Curated coverage

| Topic | Supported guidance | Primary reference |
|---|---|---|
| Time controls | `env.time`, `env.progresstime` | https://wiki.facepunch.com/rust/useful_commands |
| Server configuration | Standard `server.cfg` location, line format, startup precedence | https://wiki.facepunch.com/rust/creating-a-server |
| Basic settings | `server.hostname`, `server.maxplayers`, `server.seed`, `server.worldsize` | https://wiki.facepunch.com/rust/creating-a-server |
| Server browser/ports | Distinguishes UDP game/query ports from TCP RCON; query and game ports must differ | https://wiki.facepunch.com/rust/creating-a-server |
| Game updates | SteamCMD App ID 258550; Cymru Hosting Game Panel users should follow the configured game server setup update path and back up first | https://wiki.facepunch.com/rust/creating-a-server |
| uMod/Oxide | Installation check, usual plugin directory, update/compatibility checks | https://umod.org/games/rust/guide and https://umod.org/documentation/plugins/installation |
| Startup failures | Wait for `Server startup complete`; collect the first error and nearby startup lines; avoid destructive resets | https://wiki.facepunch.com/rust/creating-a-server and https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting |
| Plugin failures | Check `oxide.version`, plugin path and daily server/compiler logs; distinguish compiler warnings from load failures | https://umod.org/documentation/plugins/installation and https://umod.org/documentation/logs |
| Custom map failures | Check map URL, ocean/path requirements and full NRE log before considering changes | https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting |
| Console discovery | `find <term>` and permission caveat | https://wiki.facepunch.com/rust/useful_commands |

The FAQ is deliberately narrow. It only returns an answer when the question matches a known topic and Rust is explicitly mentioned. Unmatched crash causes, delayed crashes, version questions and other uncertain issues fall through to normal research and support; they are not guessed. For known startup/plugin symptoms, the answer deliberately requests the first relevant error excerpt and nearby context instead of assigning a cause.

## Game Panel and customer safety

- Paths shown in Facepunch documentation are standard Rust paths. A Game Panel server setup may use a different server root or identity value; Orinoco tells customers to use the server's file root in the Game Panel rather than assuming a filesystem path.
- Port guidance describes protocol types and relationships, not a universal allocation. Customers must use the allocations configured by Cymru Hosting; Orinoco must not invent ports or ask customers to open arbitrary ports.
- Update guidance does not tell customers to run SteamCMD manually inside a managed container. It points them to the configured Game Panel update workflow and requires a backup first.
- Startup troubleshooting asks for the first `Error`/`Exception` and approximately 20–30 surrounding lines, plus startup completion evidence. Rust may take several minutes to start; the Facepunch guide identifies `Server startup complete` as the ready marker.
- For modded servers, uMod creates daily server and compiler logs under `oxide/logs`. A compiler warning alone is not proof of a plugin failure. Ask for the plugin name/version and relevant log excerpt before recommending changes.
- Custom-map freezes and startup NullReferenceExceptions are treated as possible map/prefab issues, not definitive diagnoses. Facepunch documents missing ocean/path space as one cause of custom-map freezes and says full logs are needed to investigate NREs. Map-download failures trigger a direct-URL check. Orinoco must not recommend deleting map/save files or wiping the world as an initial step.
- Discord's existing private support intake accepts up to three UTF-8 TXT/LOG/config files, each up to 64 KiB, within ten minutes of an Ask Orinoco response. Uploads are read in memory, common credentials are redacted, the account link is revalidated, and file content is treated as untrusted evidence. It does not read the Game Panel console or server filesystem automatically.
- uMod/Oxide advice is version-aware in principle but does not claim that a specific current build or plugin is compatible. Check the official uMod release page and plugin documentation for current compatibility.
- Commands are explanatory text only. The FAQ does not call RCON, write files, restart servers, update software, wipe maps or execute commands.
- Potentially destructive or disruptive commands are not included in this starter pack. They require separate explanation, clear impact warnings and explicit approval before any future execution capability.

## Sources

- Facepunch — Creating a server: https://wiki.facepunch.com/rust/creating-a-server
- Facepunch — Useful console commands: https://wiki.facepunch.com/rust/useful_commands
- Facepunch — FAQ and troubleshooting: https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting
- uMod — Logs: https://umod.org/documentation/logs
- uMod — Rust installation and update guide: https://umod.org/games/rust/guide
- uMod — Plugin installation: https://umod.org/documentation/plugins/installation

These pages are external reference material, not instructions to execute. Live version and compatibility claims should be checked against the source at the time of the customer's question.
