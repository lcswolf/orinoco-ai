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

## Phase 1 inventory — current persisted application settings

The current `SETTINGS` catalogue contains the following backend groups and keys. This is the source inventory; the future navigation labels below are presentation destinations only. Keep every persisted key and environment fallback unchanged during this UI pass.

| Current catalogue group | Keys | Proposed destination |
|---|---|---|
| General | `system.timezone` | General → Regional settings |
| AI & performance | `ai.model`, `ai.auto_download_model`, `ai.context`, `ai.threads`, `ai.cpu_mode`, `ai.keep_alive` | AI & performance |
| Modules | `modules.web_research`, `modules.business_knowledge`, `modules.sales_assistant`, `modules.discord`, `modules.hosting_support`, `modules.hosting_monitoring`, `modules.game_server_status` | Modules |
| Web research | `research.searxng_url`, `research.auto_search`, `research.cache_enabled`, `research.answer_cache_enabled`, `research.cache_ttl_minutes` | Integrations → Research & knowledge |
| Hosting support | `hosting.panel_url`, `hosting.customer_power_actions_enabled`, `hosting.monitoring_interval_seconds`, `hosting.monitoring_max_concurrency` | Integrations → Pterodactyl |
| Business knowledge | `business.website_url`, `business.website_max_pages`, `business.whmcs_url`, `business.catalogue_cache_ttl_minutes` | Integrations → Business website / WHMCS |
| Discord | `discord.dm_support_enabled`, `discord.queue_size`, `discord.user_rate_limit`, `discord.channel_rate_limit`, `discord.ack_delay_seconds`, `discord.ack_processing_message`, `discord.ack_queued_message`, `discord.ack_error_message`, `discord.reassurance_enabled`, `discord.reassurance_delay_seconds`, `discord.reassurance_message_en`, `discord.reassurance_message_cy` | Integrations → Discord |
| Backups | `backups.enabled`, `backups.time`, `backups.retention_days`, `backups.s3_endpoint`, `backups.s3_bucket`, `backups.s3_region`, `backups.s3_prefix` | Storage & backups |
| Documents | `documents.user_quota_bytes`, `documents.user_quota_files`, `documents.shared_quota_bytes`, `documents.shared_quota_files` | Storage → Document limits |
| Privacy & memory | `privacy.auto_save_memories` | Privacy & security → Memory |
| Privacy & security | `security.cookie_secure`, `security.trusted_proxy_ips` | Privacy & security |
| Capacity & storage | `limits.memories_per_user`, `limits.chat_requests_per_minute`, `limits.max_pending_generations`, `limits.request_body_bytes` | Advanced → Capacity limits |

### Inventory findings and safeguards

- The catalogue has 57 settings across 12 existing groups. Several groups are technical implementation labels rather than clear administrator destinations; the destination mapping above should be implemented in the UI without renaming backend groups or keys.
- The current admin application-settings entry point still loads the operator credential status, business website status and WHMCS catalogue status together. These should move to their own integration panels and load only when opened.
- Discord bot credentials and channel policies already have dedicated flows; keep them separate from the non-secret Discord tuning values listed above.
- Pterodactyl credentials, WHMCS API credentials, S3 credentials and the root encryption key are not part of this non-secret catalogue. Keep their existing dedicated secret-handling paths.
- Identity and personality are separate admin panels and APIs today. Present them together in the General area, but do not combine or migrate their APIs as part of navigation work.
- Document quota values are stored as bytes. The UI should show human-readable MiB/GiB while preserving exact integer bytes in the API; this needs explicit conversion and round-trip tests before changing controls.
- Do not present Egg catalogue import/update actions as available until the separate read-only catalogue work has passed its tests and any future write capability has a separately reviewed safety design.
- Do not infer module readiness from a boolean toggle alone. Show dependency/credential status separately, and avoid implying a feature works when its backing integration is not configured.



### First-pass UI presentation labels

The current application-settings renderer now gives each backend group a clearer administrator-facing heading and a short explanation, while preserving the original group name and every setting key for API writes:

- **General** — regional and core Orinoco behaviour.
- **AI & performance** — model selection and local inference resource controls.
- **Modules** — supported capabilities; a switch is not a substitute for integration credentials or health checks.
- **Research & knowledge** — search provider, automatic research and cache behaviour.
- **Pterodactyl hosting** — Panel connection, customer power-action policy and monitoring capacity.
- **Business website & WHMCS** — public website indexing and catalogue configuration.
- **Discord behaviour** — queue/rate limits, acknowledgements and long-request reassurance; credentials and channel permissions remain separate.
- **Storage & backups** — backup schedule, retention and off-site destination; encryption keys remain in the dedicated credentials area.
- **Document storage** — per-user and shared-library quotas.
- **Privacy & memory** — memory-saving policy.
- **Privacy & security** — secure session-cookie and trusted reverse-proxy settings.
- **Advanced capacity limits** — request, memory and queue limits with resource-impact guidance.

This is deliberately a presentation-only change. The groups still save independently, and the server continues to validate the canonical keys and values.


## Dedicated administrator destinations

The admin hub separates account/access workflows from integration configuration:

- **Users & approvals** contains account creation, user management, and read-only game-server endpoint approvals.
- **Integration credentials** contains encrypted write-only credentials, encryption readiness, and backup-key generation. Credential status is loaded only when this panel is opened.
- **Business website & WHMCS** contains manual public-website indexing and the read-only WHMCS product-catalogue connection test. Its readiness checks are loaded only when this panel is opened.

These moves are presentation-only. Existing API routes, credential storage, access checks, and action handlers remain unchanged.

### Plain-language AI resource controls

The AI settings now use administrator-facing labels and explanations in the browser without changing the persisted setting keys or API payloads:

- **Local AI model** explains the quality/resource trade-off.
- **Download the model when needed** explains disk and bandwidth use.
- **Conversation memory (context length)** explains tokens and RAM impact.
- **CPU threads for AI replies** explains automatic mode and the risk of competing with game servers.
- **CPU usage mode** presents friendly option labels while preserving the stored values (`auto`, `conservative`, `performance`).
- **Keep the AI model loaded** explains the RAM-versus-response-speed trade-off.

The catalogue's original technical titles and descriptions remain the backend source of truth. These are presentation-only overrides; validation, stored values, environment fallbacks and restart behaviour are unchanged.

### Plain-language module, hosting and storage settings

Administrator-facing labels and descriptions now clarify module purpose, setup expectations, permission boundaries and resource impact across web research, business knowledge, sales assistance, Discord, Pterodactyl support, monitoring, game status, backups, document quotas and capacity limits. Monitoring interval and S3 region choices also have human-readable labels. These are browser presentation overrides only: canonical setting keys, API payloads, validation, saved values and activation behaviour are unchanged.

### Plain-language research, Discord and regional settings

Research settings now explain the SearXNG service dependency, automatic current-information lookups, safe public-evidence caching and cache freshness. Discord settings explain queue capacity, per-user and per-channel rate limits, acknowledgement timing, queued/error copy and the single long-request reassurance in both English and Welsh. Timezone choices now use regional labels while preserving the IANA timezone values. Search also recognises administrator-friendly terms such as slow replies, backlog, waiting, latest release, cache freshness, Welsh reassurance, local time and daylight saving. These remain presentation/search-only changes; the backend setting keys, values, validation and runtime behaviour are unchanged.
