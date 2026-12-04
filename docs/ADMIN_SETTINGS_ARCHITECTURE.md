# Orinoco administrator settings and control-plane design

**Status: target architecture; implementation is incremental.** This document records the product boundary agreed for Orinoco's administration experience. It does not claim that every setting is already editable in the application.

## Product rule

**Pterodactyl installs, runs, stops, restarts and updates the Orinoco application. Orinoco configures and manages Orinoco.**

Routine feature configuration must not require administrators to hunt through Pterodactyl Startup variables, edit files, use SSH or run shell commands. Pterodactyl remains the infrastructure/deployment control plane; the authenticated Orinoco administrator area becomes the application configuration control plane.

## Responsibilities

| Responsibility | Authoritative place |
|---|---|
| Install the Orinoco server and allocate infrastructure resources | Pterodactyl |
| Start, stop, restart and view the server console | Pterodactyl |
| Deploy/update the application image and manage deployment backups | Pterodactyl / release process |
| Configure AI model, inference behaviour and resource policy | Orinoco administrator settings |
| Enable/disable optional application modules | Orinoco administrator settings |
| Configure Discord, research, documents and hosting integrations | Orinoco administrator settings |
| Configure identity, personality and global assistant behaviour | Orinoco administrator settings |
| Manage application users, permissions, privacy and memory policy | Orinoco administrator settings |
| View application health, module status, safe diagnostics and performance | Orinoco administrator area |

Pterodactyl Startup variables should be reduced over time to deployment/bootstrap values that the application cannot safely own (for example, persistent data locations, bind/port wiring and the root encryption key). They must not remain the normal user-facing control surface for feature switches or routine application settings.

## Settings experience

The administrator area should provide:

- Clearly grouped pages for General, AI & performance, Modules, Integrations, Users & access, Privacy & security, and Monitoring.
- Search across setting names, descriptions and groups; results link directly to the setting.
- Plain-language descriptions, safe defaults, validation, and dependency explanations.
- Explicit states: enabled, disabled, needs configuration, unavailable/not implemented, and restart required.
- Separate ordinary-user and administrator experiences. Hiding a control in the browser is never a substitute for server-side authorization.
- Responsive layouts and accessible controls; routine configuration should not require technical knowledge of environment variables.

## Configuration storage and precedence

1. Application-owned settings are stored persistently in Orinoco's database, with schema-versioned migrations and safe defaults.
2. The database is the source of truth for administrator-managed application settings. Environment variables provide deployment/bootstrap defaults or hard infrastructure constraints, not a competing day-to-day settings store.
3. On first boot or upgrade, missing database settings may be seeded from supported environment defaults. Existing administrator choices must not be silently overwritten on later restarts or upgrades.
4. Secrets entered through Orinoco (such as integration tokens) must be encrypted at rest using a deployment-provided root key. APIs must return only presence/configuration status and never return secret values. The root encryption key itself remains a deployment secret and must never be editable or displayed in the ordinary settings UI.
   The Discord bot token follows this separate credential path: it is stored in a dedicated encrypted credential table, managed through an administrator-only write-only API, and loaded by the isolated Discord worker. The legacy hidden `DISCORD_TOKEN` environment variable remains a fallback during migration; an explicitly saved credential takes precedence. Credential replacement/removal requires an Orinoco restart.
5. Never log secret values, prompts, generated responses, personal memories or document contents while applying or diagnosing configuration.

## Change and restart lifecycle

1. An administrator edits a setting and submits it.
2. The server authenticates the administrator, verifies CSRF protection, validates the value and checks dependencies.
3. The server stores the change transactionally and records a safe audit event (setting identifier, actor, timestamp and outcome; never secret values).
4. The interface reports whether the change is hot-reloadable or requires a restart. The initial implementation should conservatively mark process-wide changes as restart-required.
5. The administrator restarts Orinoco using Pterodactyl. Orinoco loads the persisted configuration at startup and reports applied settings and any safe validation failures.
6. If startup validation fails, Orinoco must fail safely or retain the last known-good configuration where technically possible; it must not partially enable a broken integration or silently discard the previous valid value.

Do not promise that Orinoco can restart its own Pterodactyl process unless a separately secured and explicitly approved mechanism is designed. The normal restart action remains in Pterodactyl.

## Module lifecycle

A module's enabled state is not just a visual toggle. The backend must enforce it:

- Disabled modules do not register active routes, schedule background work, poll external services or accept integration events.
- The UI reflects dependency and credential readiness before enabling a module.
- Disabling a module preserves its configuration and stored data by default; deletion is a separate, explicit administrator action with clear consequences.
- Module state is checked server-side on every relevant route and worker entry point.
- Unimplemented features are shown as unavailable/not implemented, not as working toggles.
- Optional modules must not impose unnecessary CPU, memory or network work when disabled.

## Resource-aware AI settings

AI settings should expose safe, validated controls for model choice, context, inference threads and concurrency. Automatic resource detection and conservative defaults should remain available for small VPS deployments. Explicit administrator values must be bounded by detected container/VPS limits; settings must never allow an accidental resource request that exceeds available capacity without a clear warning.

The product should remain useful on modest hardware, with optional modules off by default where appropriate. Larger VPS resources should improve headroom and model choices rather than become a hard requirement.

## Delivery plan

Implement incrementally, with tests and documentation for each stage:

1. **Inventory and classification:** enumerate current environment-backed settings, existing admin APIs, identity/persona settings and module status. Classify each as app setting, deployment-only value, secret, user preference or not-yet-implemented capability.
2. **Persistent settings foundation:** add typed schemas, versioned storage, safe defaults, validation, migration/seed rules and admin-only API endpoints.
3. **Admin settings interface:** add grouped pages, search, save/validation feedback, restart-required indicators and safe module readiness.
4. **Move settings in slices:** migrate AI/performance and module configuration first, then integration credentials and remaining application settings. Keep compatibility with existing deployments during migration and document any one-time action.
5. **Runtime enforcement:** ensure module switches stop routes/workers and settings load predictably after restart.
6. **Verification:** automated API/security/migration tests, frontend tests, small-resource tests, upgrade/rollback tests and a live Pterodactyl Panel test.

Do not remove existing Egg variables or change their semantics until the corresponding Orinoco-owned setting has shipped, migrated existing values safely, and been verified on a real test installation.

## Acceptance criteria

- An administrator can find a setting through search without knowing its environment-variable name.
- All routine application feature configuration is done in Orinoco, not Pterodactyl.
- Pterodactyl remains sufficient for install, start/stop, restart, console and image update operations.
- Settings survive restart, container replacement and application upgrades.
- Secrets are write-only through APIs, encrypted at rest and absent from logs.
- Disabled modules perform no background work and reject direct API access.
- Invalid changes are rejected without corrupting the last known-good configuration.
- Existing installations migrate without losing their current effective configuration.
- Standard users cannot read or modify administrator settings.


## Runtime settings delivery status

The first runtime integration uses a process-startup snapshot: persisted, typed settings override their legacy environment fallback after restart. The web process loads the snapshot during startup; isolated workers load it lazily. Settings remain non-secret and allowlisted. The admin interface groups settings by category, supports search, uses switches for booleans and dropdowns for declared finite choices, and labels saved changes that still need a restart.

Currently integrated in the catalogue:
- AI model selection (dropdown), automatic model downloads, context length, inference thread count, CPU performance mode and Ollama keep-alive
- Web research, Discord text, hosting support and game-server status module switches, plus their non-secret service URLs
- Server timezone, encrypted backup enablement, daily schedule, retention and non-secret S3 destination settings
- Global permission for automatic memory saving, still subject to each user's own preference
- Per-user memory allowance and application request-body limit
- Private and shared document-library file-count and storage quotas
- Secure session-cookie policy and strictly validated trusted reverse-proxy allowlists
- Maximum waiting chat requests, per-user web-chat rate limits, Discord incoming queue size, per-user/per-channel Discord rate limits, processing acknowledgement delay and editable processing/queued/error messages

The catalogue is intentionally being expanded in stages. Identity/personality, user preferences, account integrations and diagnostics remain in their dedicated administrator/workspace sections within the Orinoco settings hub. Discord channel allowlists and mention-only/natural participation are managed in the dedicated Discord channel-access section. Trusted-proxy and cookie-security controls are now administrator-managed under Privacy & security, with strict proxy-range validation and restart-required activation. Secrets, encryption keys, proxy bind settings and persistent storage paths remain protected deployment settings. Backup encryption keys, S3 access credentials and storage paths remain protected deployment settings; they are not exposed as ordinary editable text fields. Pterodactyl remains responsible for deployment ports, container resource limits and process lifecycle. Migrated routine settings remain as hidden, non-editable Egg fallbacks for existing installations; deployment-only values and secret credentials stay in Pterodactyl. Do not delete legacy variables until the upgrade path has been exercised on production-like installations.
