# Discord server manager

The `/server` command opens a private, time-limited server selector for the active linked Pterodactyl account.

## Current server manager behaviour

- Requires Discord DM support and the hosting-support module to be enabled.
- Requires the customer's linked Pterodactyl account.
- Lists only servers returned by that customer's Client API credential.
- Limits the dropdown to Discord's 25-option maximum; `/servers` remains available for the complete inventory.
- Selecting a server fetches a fresh Pterodactyl resource snapshot and displays its reported state and available CPU/memory metrics.
- **Start**, **Restart** and **Stop** controls prepare customer-scoped actions through the existing power-action policy. Each action rechecks the linked account, Panel credential, server permissions and current state, then requires a separate requester-bound confirmation that expires after five minutes. The server is not changed until approval; the existing audit and post-action verification remain in force.\n- **Ask Orinoco** opens a private modal for a free-text support request associated with the selected server. Its guidance accurately explains that live status and power controls are available, while direct console, file, plugin, backup and game-setting access are not exposed by this workflow.
- The modal rechecks the linked account before passing a request to the chat service, does not persist the exchange or auto-save memories, and instructs the model not to claim unverified access or completed changes.
- Menus are bound to the requesting Discord user and expire after three minutes.

## Not yet enabled

This manager is workload-neutral: Pterodactyl can host game servers, bots, applications and other services. Orinoco must not assume a selected server is Minecraft or even a game server. The manager currently provides generic Start, Restart and Stop actions plus support chat; workload-specific diagnostics and tasks must be added as separate, explicitly supported integrations. It does not execute arbitrary console commands, edit files, install plugins, change application settings, or reset data.

Customers can still use `/servers` for the existing text inventory and the existing natural-language power-action flow.


## Private text attachment follow-up

After Ask Orinoco responds, the customer may send up to three small UTF-8 text logs or configuration files in the same DM within ten minutes. Supported extensions are TXT, LOG, CFG, CONF, INI, PROPERTIES, YML, YAML, JSON, TOML and MD. Each file is limited to 64 KiB and combined extracted text is bounded.

- Uploads are read in memory only; they are not written to disk or added to the document library.
- Common password, token, API-key, bearer and Discord-token patterns are redacted before model ingestion.
- The pending request is process-local, bound to the Discord user and linked Panel user, expires after ten minutes, and is consumed once.
- The account link is revalidated before analysis.
- The model is instructed to treat file content as untrusted evidence, not instructions. No file is executed, edited or applied.
- Unsupported formats, binary content and oversized uploads are rejected.

Images, ZIP archives, PDFs and other binary formats are not yet supported by this Discord intake. Screenshots and image-based logs need a separate, verified vision workflow.
