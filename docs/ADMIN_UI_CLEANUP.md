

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

- The catalogue has 52 settings across 12 existing groups. Several groups are technical implementation labels rather than clear administrator destinations; the destination mapping above should be implemented in the UI without renaming backend groups or keys.
- The current admin application-settings entry point still loads the operator credential status, business website status and WHMCS catalogue status together. These should move to their own integration panels and load only when opened.
- Discord bot credentials and channel policies already have dedicated flows; keep them separate from the non-secret Discord tuning values listed above.
- Pterodactyl credentials, WHMCS API credentials, S3 credentials and the root encryption key are not part of this non-secret catalogue. Keep their existing dedicated secret-handling paths.
- Identity and personality are separate admin panels and APIs today. Present them together in the General area, but do not combine or migrate their APIs as part of navigation work.
- Document quota values are stored as bytes. The UI should show human-readable MiB/GiB while preserving exact integer bytes in the API; this needs explicit conversion and round-trip tests before changing controls.
- Do not present Egg catalogue import/update actions as available until the separate read-only catalogue work has passed its tests and any future write capability has a separately reviewed safety design.
- Do not infer module readiness from a boolean toggle alone. Show dependency/credential status separately, and avoid implying a feature works when its backing integration is not configured.

