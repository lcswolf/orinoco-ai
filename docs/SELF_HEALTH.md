# Orinoco Self-Health Monitoring

**Status: independent watchdog, supervised-worker heartbeats, Discord queue pressure and deduplicated administrator alerts are implemented; long-term metric history and external host monitoring remain outstanding.**

Orinoco now has a lightweight watchdog process supervised separately from the FastAPI web process. It runs read-only checks on a bounded interval and writes a small, private runtime state file. The administrator can view the latest aggregated observations at `/api/admin/health`.

## Implemented in this milestone

- A separate `orinoco.health_watchdog` process is started by Supervisor and automatically restarted if it exits.
- The default polling interval is 30 seconds. `ORINOCO_HEALTH_INTERVAL_SECONDS` accepts 10–300 seconds; invalid values fall back to 30 seconds.
- The watchdog probes only the local loopback web service; it uses Pterodactyl's assigned `SERVER_PORT` (default 8000) and rejects non-loopback probe URLs.
- It checks:
  - **Web liveness:** the local `/healthz` endpoint responds with the expected Orinoco identity.
  - **Model readiness:** the local `/readyz` endpoint reports whether the configured Ollama model is ready. A missing/unavailable model is degraded rather than a web-process failure.
  - **Database:** a read-only SQLite `quick_check(1)`; it never creates, migrates or writes to the database.
  - **Disk headroom:** warns below 512 MiB free or when usage cannot be checked.
  - **Container resources:** reports cgroup CPU allocation and interval-based CPU utilisation from cumulative cgroup usage counters, plus memory limit/current/available bytes where available. Utilisation is measured against allocated CPU capacity over consecutive watchdog samples; the first sample and unavailable/reset counters are omitted rather than guessed. Memory headroom warns below the greater of 256 MiB or 10% of the configured limit; unavailable cgroup memory figures are omitted rather than guessed.
- State is written atomically with owner-only permissions to `/tmp/orinoco-health-watchdog.json` by default. The path can be changed with `ORINOCO_HEALTH_STATE_PATH`. A bounded 24-hour resource history stores one allowlisted sample every 10 minutes (up to 144 samples) for CPU utilisation/capacity and memory usage/headroom.
- The administrator-only `GET /api/admin/health` endpoint returns the latest state through the existing freshness-aware aggregator. Missing, malformed or older-than-90-second observations become unknown; old successful checks are never presented as current.
- The admin health panel displays CPU allocation and memory use/headroom when those bounded values are available.
- Watchdog console output contains only the overall state and check count. It does not log prompts, replies, customer content, credentials, exception messages or raw provider responses.
- Fixed watchdog component transitions are reconciled with the existing administrator operational-alert centre. Degraded and failed states open warning/critical alerts; healthy observations recover them. Repeated polls do not create duplicate events or inflate occurrence counts. Unknown or unmapped observations leave existing alert state unchanged.
- Alert reconciliation uses only fixed component/code identifiers and status values. It does not store observation summaries, customer identifiers, prompts, replies or raw diagnostic metadata. If the alert database is unavailable, health collection continues and only a safe error type is logged.
- Enabled optional workers publish privacy-safe heartbeats containing a fixed component name, status, UTC observation timestamp and a process-start timestamp generated once per worker process. The administrator can see how long the current process has been running; heartbeat refreshes do not reset this age. The watchdog keeps a bounded, private rolling 15-minute history of process identity changes, reports recent restart counts and stable runtime, and warns after three observed restarts in that window. A first observation establishes a baseline; restarts that occur entirely between watchdog polls cannot be counted. Files are atomically written with owner-only permissions.
- The backup scheduler emits a process heartbeat while automatic backups are enabled. When automatic backups are enabled, the watchdog also reads the bounded local scheduler status file and reports whether a recent daily backup cycle succeeded, failed or is overdue; it never exposes stored exception text, backup filenames or storage paths. Discord reports gateway readiness/disconnects/reconnects and a separate queue-worker heartbeat.
- The Discord queue heartbeat fails if the queue task exits and warns when the waiting queue reaches 6 of 8 slots, the oldest request waits at least 120 seconds, or the active request runs for at least 300 seconds. The private heartbeat also exposes bounded queue depth, oldest wait and active duration in `/api/admin/health`; it contains no message text, Discord IDs or customer identifiers.
- The watchdog includes only configured workers: backup scheduler when `ORINOCO_BACKUP_ENABLED=true`, and Discord when `ENABLE_DISCORD` is enabled and a token is configured. Disabled optional modules are not marked unhealthy.
- Missing or invalid worker heartbeat data is reported as unknown; stale observations become unknown through the existing 90-second freshness rule.

## Health dimensions

Keep these states distinct:

- **Liveness:** is the web process responding?
- **Readiness:** can the selected local model currently accept work?
- **Degraded:** the web process is alive but a dependency or resource check is impaired.
- **Unhealthy:** a required check has failed, such as web liveness or database integrity.
- **Unknown:** there is no valid, sufficiently recent observation.

A successful `/healthz` response still does not imply that every Orinoco module is healthy.

## Not yet monitored

This milestone deliberately does not claim to monitor:

- durable job progress, model-generation worker restart counters or proof that a long-running request is making forward progress (the Discord queue now reports wait and active duration, but cannot inspect inference progress);
- scheduler lag and durable queue progress (backup-cycle completion is now checked from the scheduler's private status file, but this does not yet measure general job progress);
- Discord request-level progress beyond queue wait and active duration; a long-running request is flagged for investigation, not forcibly cancelled;
- Pterodactyl or other provider adapter latency;
- per-process/container CPU and memory trends;
- restart-loop visibility is now available from the bounded 15-minute process-identity history; automatic restart/recovery actions remain deliberately out of scope;
- a long-term CPU/memory metric chart or external host-level uptime history.

These should be added through provider-neutral monitor adapters and coordinated with the adaptive incident scheduler in [#61](https://github.com/lcswolf/orinoco-ai/issues/61). Health checks remain observational and never invoke customer-server mutations.

## Independent monitoring boundary

The watchdog is a separate supervised process, so it can detect a failed/unresponsive web process while Supervisor and the container remain alive. If the watchdog itself stops, its last report becomes unknown after 90 seconds; Supervisor is configured to restart it.

This is **not** an external host-level monitor. It cannot report total VPS, Docker host, network or Supervisor failure if the whole environment is unavailable. Use a host-level uptime check against `/healthz` (and optionally `/readyz`) for that final failure boundary. A future host heartbeat integration is still required for automated private alerts.

## Safe operation and privacy

- Checks are read-only and provider-neutral.
- The database probe uses SQLite read-only mode and performs no migrations.
- The model probe calls only the local readiness endpoint; it does not run inference or download models.
- The watchdog never calls Discord, Pterodactyl or customer game servers.
- No prompts, replies, memories, documents, tokens, credentials, raw logs or customer identifiers are stored in health state.
- This milestone does not yet gate state-changing operations based on health. The shared approval/permissions engine and incident policy work remain separate dependencies.

## Tests

Automated tests cover loopback-only probing, web/model/database/disk status mapping, read-only database checks, owner-only state permissions, stale/missing/malformed state, symlink refusal and bounded state output. CI container smoke tests verify the new supervised process configuration.

## Next steps

1. Extend heartbeats to the durable scheduler and backup completion state; the Discord queue heartbeat currently reports task liveness and queue pressure, not request-level progress.
2. Expose queue depth/age and model-worker restart/failure counters without recording request contents.
3. Add Discord and provider-neutral adapter health only when those modules are enabled.
4. Extend CPU/memory telemetry with recovery stability windows and operator alerts.
5. Extend existing administrator alerts with external host heartbeat events and configurable delivery preferences.
6. Add an external host-level heartbeat/uptime integration.
7. Integrate health gates with the approval/permissions engine so unsafe state-changing operations fail closed.

## Related work

- Adaptive scheduler and incident core: [#61](https://github.com/lcswolf/orinoco-ai/issues/61)
- Shared approval/permissions engine: [#63](https://github.com/lcswolf/orinoco-ai/issues/63)
- Health aggregation contract: [#76](https://github.com/lcswolf/orinoco-ai/pull/76)
