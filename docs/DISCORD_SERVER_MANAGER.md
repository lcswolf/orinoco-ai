# Discord server manager

The `/server` command opens a private, time-limited server selector for the active linked Pterodactyl account.

## Current first-stage behaviour

- Requires Discord DM support and the hosting-support module to be enabled.
- Requires the customer's linked Pterodactyl account.
- Lists only servers returned by that customer's Client API credential.
- Limits the dropdown to Discord's 25-option maximum; `/servers` remains available for the complete inventory.
- Selecting a server fetches a fresh Pterodactyl resource snapshot and displays its reported state and available CPU/memory metrics.
- **Ask Orinoco** opens a private modal for a free-text support request associated with the selected server.
- The modal rechecks the linked account before passing a request to the chat service, does not persist the exchange or auto-save memories, and instructs the model not to claim unverified access or completed changes.
- Menus are bound to the requesting Discord user and expire after three minutes.

## Not yet enabled

This first stage does not execute console commands, edit files, install plugins, change game settings, or reset worlds. It does not provide power buttons yet. Those operations require dedicated, narrowly allowlisted adapters, fresh permission checks, previews, backups where applicable, and explicit approval. The existing confirmation-gated power-action flow remains unchanged.

Customers can still use `/servers` for the existing text inventory and the existing natural-language power-action flow.
