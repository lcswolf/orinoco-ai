# Modular Feature Architecture

**Status: architecture contract; trusted built-in lifecycle foundation implemented, application integration pending.**

## Purpose

Modularity is a core Orinoco design rule. Features must be independently configurable and operable so the installation owner can add, enable, disable and eventually remove capabilities without destabilising the assistant.

This document defines the boundaries and lifecycle expected of every built-in feature module. A small runtime manager now supports static trusted registration, dependency resolution, start/stop callbacks and cleanup ownership. It is not yet wired into application startup, does not persist desired state or expose an Admin UI, and does not provide hot-unloading.

## Non-negotiable design rules

1. **Core is permanent.** Orinoco Core cannot be disabled, uninstalled or made dependent on an optional feature.
2. **Features are optional.** Discord, Hosting Support, diagnostics, research, knowledge, monitoring, WHMCS and voice must not be required for core chat or application startup unless a specific feature explicitly depends on them.
3. **Explicit dependencies.** Modules declare dependencies by stable module ID and compatible contract version. No hidden imports or circular dependencies.
4. **Narrow contracts.** Modules interact through documented core services and versioned interfaces, not another module's private implementation.
5. **Trusted code only.** The initial system manages built-in, reviewed application modules. The Admin UI must not download, import or execute arbitrary third-party Python packages.
6. **Controlled activation.** Initially, configuration changes are staged and applied on a controlled application restart. Do not claim safe hot-unloading.
7. **Complete cleanup.** Disabled modules own no active routes, commands, event handlers, scheduled jobs, workers, subscriptions or background tasks.
8. **Data preservation.** Disabling a module preserves its configuration and customer data. Uninstalling code/data is a separate explicit, audited operation with retention and migration rules.
9. **Least privilege.** A module receives only the core services and capabilities it needs. It cannot grant permissions, bypass account ownership or expand Game Panel permissions.
10. **Tenant safety.** Every guild/customer-scoped operation carries immutable scope. No global mutable current-guild/current-customer state.

## Architecture layers

### Orinoco Core

Core remains available regardless of optional modules and owns:

- application startup and shutdown;
- authentication and session security;
- account, guild and customer identity boundaries;
- permission and capability enforcement;
- configuration validation and persistence;
- database access and migration coordination;
- structured logging, audit events and health aggregation;
- bounded task/event lifecycle primitives;
- module discovery, dependency resolution and lifecycle supervision;
- shared resource limits, rate limits and safe error handling.

Core services are not owned by optional modules. A module may use a core service only through its documented interface.

### Built-in feature modules

Initial candidates (not all implemented as managed modules yet):

| Stable ID | Responsibility | Notes |
|---|---|---|
| `discord` | Discord commands, interactions and community features | Discord is the priority customer interface. |
| `hosting_support` | Cymru Hosting Game Panel provider integration | Customer-scoped API access; permissions rechecked per operation. |
| `diagnostics` | Investigation, console snapshots and log analysis | Read-only by default; log access requires the relevant consent/permission. |
| `knowledge` | Approved FAQs, playbooks and game information | Provenance, freshness and tenant scope required. |
| `ai_reasoning` | Local inference, adaptive reasoning and response synthesis | Optional; deterministic bot workflows continue without it. |
| `web_research` | Search and public webpage retrieval | External content is untrusted input. |
| `monitoring` | Health checks, scheduled checks and alerts | Opt-in where customer monitoring is involved; read-only by default. |
| `whmcs` | Hosting products, pricing and support-ticket integration | Separate credentials and explicit customer consent. |
| `voice` | Speech recognition and speech output | Optional future module; listening only after explicit activation. |

Facebook Messenger remains optional future work and must not complicate the Discord-first design.

### Interfaces and adapters

A feature module may contribute only through declared extension points, for example:

- application services;
- authenticated API routers;
- Discord command/interaction handlers;
- event subscribers;
- scheduled jobs and supervised workers;
- health checks and diagnostics;
- private Admin UI settings/status descriptions.

Registration must happen only while the module is enabled and successfully starting. A disabled or failed module contributes none of these extensions.

## Manifest and contract

Each built-in module must have a manifest with, at minimum:

- stable machine ID (lowercase, immutable);
- human-readable name and description;
- module version and supported module-contract version;
- declared dependencies and compatible version ranges;
- default enabled state;
- configuration schema/version and safe defaults;
- required capabilities/core services;
- declared extension points;
- data ownership and retention/migration notes.

Manifests are metadata, not executable configuration. They must never contain credentials or secret values. Unknown fields, duplicate IDs, invalid versions and unsupported contract versions are rejected with a clear diagnostic.

## Lifecycle and status

Desired configuration and observed runtime status are separate concepts.

| State | Meaning |
|---|---|
| Disabled | Module is intentionally not active. |
| Starting | Dependencies and configuration are being validated and resources acquired. |
| Running | Startup completed and declared extensions are registered. |
| Stopping | New work is rejected while owned work/resources are being released. |
| Error | Module could not start or failed its lifecycle; safe diagnostics are available. |
| Needs configuration | Module is enabled by intent but required non-secret settings are missing. |

Persist the desired enabled state; derive runtime state from the current process. Do not persist a stale `Running` state across restarts.

### Startup

1. Load and validate core configuration.
2. Discover only the statically trusted built-in module catalogue.
3. Validate IDs, manifest versions, dependencies and configuration schemas.
4. Reject missing dependencies, disabled required dependencies and cycles before activating modules.
5. Resolve a deterministic dependency-first startup order.
6. For each enabled module, create a scoped lifecycle context and acquire resources.
7. Register routes, commands, listeners and jobs only after successful activation.
8. If activation fails, unregister partial contributions and release acquired resources in reverse order. Mark the module Error and prevent dependent modules from starting; continue unrelated modules where safe.

### Shutdown

- Stop accepting new work for the module.
- Cancel or drain owned jobs/tasks with bounded deadlines.
- Unregister listeners, routes, commands and scheduled work where supported by the host lifecycle.
- Close clients, sessions and other acquired resources.
- Release resources in reverse acquisition/dependency order.
- Log a structured outcome without secrets or raw customer content.

No module may create untracked background tasks. All long-running work must be registered with a core-owned lifecycle/task supervisor.

## Dependencies and failure policy

- Dependencies are explicit, versioned and resolved deterministically.
- Core is an implicit dependency and cannot be declared optional.
- Circular dependencies, missing modules, incompatible versions and enabled modules whose required dependencies are disabled are configuration errors.
- A module failure must not silently enable an alternative implementation or weaken permissions.
- A failed optional module must not take down unrelated modules or deterministic core functions.
- Dependants of a failed required module remain inactive and explain the dependency failure.
- Dependency checks run before saving a configuration change and again during startup.

## Enable, disable and uninstall behaviour

### Enable

Validate the module, dependencies and required configuration. Persist desired state as enabled and mark the change as pending restart. Do not report it as Running until startup succeeds.

### Disable

Check dependants first. Refuse the change or require those dependants to be disabled in the same validated change set. Persist desired state as disabled and apply on controlled restart. Preserve configuration and all module-owned data.

### Uninstall

Uninstall is not the same as disable. It requires a separate explicit owner/admin action, a preview of affected data and dependencies, an audit event, and a documented retention/migration decision. Customer records must not be silently deleted when module code is removed.

## Configuration and secrets

- Validate module settings against a versioned schema before persistence and before startup.
- Keep non-secret settings separate from secret references.
- Store credentials in the existing protected server-side secret/configuration mechanism; manifests and ordinary settings responses contain references or configured/not-configured status only.
- Never return secret values to the browser, Discord, prompts, logs or diagnostic bundles.
- Preserve valid settings when a module is disabled or upgraded.
- Migrations must be additive, versioned and covered by backup/rollback procedures.

## Admin UI and access control

The module manager belongs only in the private Orinoco Admin UI.

- Every module-management API endpoint enforces authenticated installation-owner or explicitly granted web-admin authority server-side.
- No public customer dashboard, registration or self-promotion.
- Discord trusted staff identity and local guild roles do not grant Admin UI access.
- Customers and ordinary Discord members cannot enable modules or change installation-wide configuration.
- State-changing requests require the existing CSRF protections and audit trail.
- The UI must distinguish desired state, runtime state, configuration status and restart requirement.
- Show dependency blockers and safe, actionable errors before applying changes.

## Tenant and integration boundaries

- Guild-specific settings remain keyed by immutable Discord guild ID.
- Customer-specific settings/data remain scoped to the authenticated customer/account.
- A module cannot use a global current-guild or current-customer variable.
- Shared knowledge must be explicitly approved and non-personal; customer logs, server snapshots and account information never become global knowledge by default.
- Hosting Support must use the customer's authorised Client API context and re-check exact server access immediately before sensitive reads/actions.
- Disabling a module stops its scheduled checks and notification delivery; customer consent is never inferred from installation-level enablement.

## Testing and acceptance

The module framework is not ready for production until tests prove:

- Core cannot be disabled or removed.
- Discovery is limited to the trusted built-in catalogue.
- Duplicate IDs, invalid manifests, unsupported contract versions and invalid configuration fail closed.
- Dependency ordering is deterministic; missing dependencies and cycles are rejected.
- Disabled modules register no routes, commands, listeners, jobs or workers.
- Partial startup failure rolls back all resources acquired by that module.
- Shutdown releases resources in reverse order and respects bounded timeouts.
- A module failure does not prevent unrelated safe modules from starting.
- Desired state survives restart while runtime state is recalculated.
- Disable/re-enable preserves settings and customer data.
- Uninstall is separate, explicit, audited and retention-aware.
- Secrets never appear in module status, API responses, logs, prompts or support bundles.
- Unauthenticated users, customers and Discord staff without a separate web-admin grant cannot manage modules, including through direct API calls.
- Guild/customer isolation and permission revocation apply to every module entry point.
- CI uses mocks and local fixtures only; no production Discord guild, customer server or live hosting panel is contacted.

## Delivery plan

1. **Architecture contract:** this document and a linked project issue.
2. **Core registry:** static trusted catalogue, manifest validation, dependency graph and lifecycle state model (foundation exists; full manifest/config contract remains).
3. **Lifecycle manager:** isolated startup/rollback/shutdown primitive with resource cleanup and deterministic failure handling (implemented; application wiring remains).
4. **Persistent settings:** desired enabled state and schema-validated per-module configuration, staged for restart.
5. **Private Admin UI:** status, enable/disable, dependency explanation and restart notice.
6. **Pilot migration:** wire one low-risk optional feature first; verify disable/re-enable and data preservation.
7. **Incremental migration:** move existing features only when their interfaces and tests are ready.
8. **Architecture enforcement:** tests and CI checks that prevent optional modules from becoming hidden core dependencies.

Do not attempt a whole-project rewrite. Existing features remain in place until each migration is independently tested and safe.
