# Orinoco admin UI and settings cleanup

**Status:** implementation plan for an incremental UI/configuration refactor. Existing behaviour and API contracts must be preserved unless a separately tested migration is included.

## Goals
- Make the administrator area easy to navigate without requiring knowledge of environment-variable names or implementation details.
- Give each setting one clear home and one clear save/apply lifecycle.
- Keep ordinary user preferences separate from global administrator configuration.
- Preserve Orinoco's custom visual identity: dark navy/blue surfaces, restrained purple accents, existing Orinoco mascot/branding, responsive layouts.
- Keep advanced controls available without putting them in the way of routine tasks.

## Findings from the current UI
- The admin dashboard and the account-settings modal both provide entry points to overlapping admin areas.
- Application settings are rendered as one long page grouped by backend labels, mixing modules, service endpoints, tuning, capacity, backups, security and Discord behaviour.
- Several related areas live outside that settings list (identity, personality, Discord channel access, credentials, diagnostics and trusted sources), so administrators must know which panel owns a setting.
- The dashboard's Optional features card still says module switches are managed in the Pterodactyl Egg, while the settings architecture says routine feature configuration belongs in Orinoco. This is confusing and must be reconciled without prematurely removing legacy Egg variables.
- The global save action batches unrelated settings together. This makes it harder to understand what is being changed and increases the chance of accidental edits.

## Proposed information architecture
1. **Overview** — system readiness, configuration warnings, pending restart count, module readiness and shortcuts.
2. **General** — assistant identity, organisation/purpose, timezone and language policy.
3. **AI & performance** — model, context, CPU mode/threads, keep-alive and request/concurrency limits.
4. **Modules** — feature enablement and dependency/readiness explanations. Disabled means no worker/polling/route activity; do not show unimplemented features as working toggles.
5. **Integrations**
   - Discord: bot connection, channel allowlists, response mode, queue/acknowledgement and status publishing.
   - Hosting: Pterodactyl connection, customer linking, monitoring and power-action policy.
   - Research & knowledge: SearXNG, trusted sources, business website and Egg catalogue.
   - WHMCS: catalogue connection and sales-assistant policy.
6. **Storage & backups** — document quotas, backup schedule/retention and off-site destination configuration.
7. **Users & access** — accounts, roles, sessions and user-level access.
8. **Privacy & security** — memory policy, cookies, trusted proxies, secret readiness and credential rotation.
9. **Monitoring & diagnostics** — health, performance, action history, logs and support bundles.
10. **Advanced** — capacity limits and less commonly changed controls, with safe defaults and clear impact descriptions.

Identity and personality should be presented together under General, while preserving their separate backend APIs until a deliberate consolidation is justified.

## Interaction rules
- Left-side admin navigation with a clear page title, short explanation and breadcrumb/back navigation.
- Search across setting title, description and category; search results open the exact setting.
- Each logical section has its own Save button and feedback. Never silently save unrelated sections.
- Show unsaved changes, validation errors beside the relevant control, last-saved state and whether restart is required.
- Separate **Saved** from **Active**. Show a persistent restart notice only when pending changes actually require it.
- Use switches for booleans, dropdowns for finite choices, bounded numeric controls for numeric values, and masked write-only inputs for secrets.
- Explain dependencies and why a control is disabled. Do not render nonfunctional controls.
- Keep secret values out of API responses, page source, logs and client-side state. Display configured/not configured only.
- Preserve server-side authorization and CSRF protection; hiding admin navigation is not a security boundary.
- Responsive and keyboard accessible; avoid giant modal forms on mobile.

## Delivery phases
1. **Inventory and IA:** map every current admin panel, API, settings key, credential and deployment-only variable to one destination. Identify duplicates and stale labels.
2. **Navigation shell:** replace overlapping entry points with a consistent admin navigation and overview while keeping existing panels/API behaviour.
3. **Settings groups:** split the monolithic application settings page into focused sections with independent save scopes and clear pending/restart status.
4. **Integrations and credentials:** give Discord, Pterodactyl, SearXNG, WHMCS, backups and trusted sources consistent connection/readiness cards and write-only credential handling.
5. **Polish and verification:** responsive/accessibility pass, frontend tests, API authorization tests, settings migration/upgrade tests and a production-like Pterodactyl acceptance checklist.

## Non-goals / safety
- Do not remove or rename Pterodactyl Egg variables until migration from existing installations is tested and documented.
- Do not move the root encryption key, storage paths, bind ports or container resource limits into ordinary app settings.
- Do not merge credential forms with ordinary non-secret settings.
- Do not change runtime semantics merely to make the UI look cleaner.
- No live deployment, beta publish or merge as part of this branch without explicit approval.
