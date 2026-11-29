# Performance and optimisation baseline

**Status: source review complete; runtime measurements pending.** This document separates verified implementation facts from hypotheses that need measurement. Do not change resource limits, database journaling, dependency groups or scheduling defaults solely on the basis of this review.

## Current baseline

- CPU inference is intentionally local. Ollama is configured for one parallel request, one loaded model, a 2048-token default context and a five-minute keep-alive.
- Effective CPU allocation is detected from host count, affinity, cpuset and cgroup quota. The startup profile is cached for inference thread selection.
- Diagnostics calls `detect_resources()` independently, so its memory-current reading is refreshed for each diagnostics run. The cached startup profile is not used as the live memory meter.
- Administrator diagnostics retain a thread-safe, process-local history of at most 20 model-call samples. It records allowlisted token counts and timing fields only; history is reset at process restart and does not include prompts or replies. The displayed model-call timing excludes queue waiting and context preparation.
- SQLite connections are transaction-scoped, use foreign keys and a 10-second busy timeout. The schema creates indexes for common owner/conversation/time access patterns and uses FTS5 for document retrieval.
- Web research and Pterodactyl calls use bounded asynchronous HTTP clients. The webpage fetcher applies DNS pinning, redirect checks, response size limits and timeouts.
- Document extraction libraries are imported inside the format-specific extraction functions, avoiding their import cost until that format is used. They are nevertheless installed in the main runtime image.
- The S3 SDK is imported only when remote backup upload is requested; local encrypted backups do not need to import it. However, the main image currently installs it and the backup scheduler runs from the main environment.
- Discord is optional. Its worker is started only when enabled and has a separate hash-locked virtual environment using system site packages.
- Backup encryption and decryption process data in bounded chunks rather than loading the entire encrypted backup into memory.

## Optimisation candidates

### 1. Establish repeatable container measurements

Before changing packages or base-image layers, record the current image compressed and unpacked size, build duration, cold start duration, idle RSS, peak RSS during model load, and disk usage after the selected model is downloaded. Compare identical architecture, image source and model settings. Keep model weights separate from application image measurements.

### 2. Split optional document and remote-backup dependencies

The current main lock includes PDF, Office document and S3-compatible backup libraries even when a deployment does not use those capabilities. Extraction imports are already lazy, but the packages still contribute to image size and installed footprint.

Prototype dependency groups for core runtime, document formats and remote backup. Preserve a fully featured default image unless optional-feature packaging is proven compatible with the Pterodactyl Egg and all supported installation paths. Keep every lock hash-pinned. Test each feature-on and feature-off combination, including backup restore and document parsing, before adopting a split.

### 3. Benchmark SQLite before enabling WAL or adding indexes

The database currently opens a transaction-scoped connection per operation and sets a 10-second busy timeout. WAL may improve reader/writer coexistence, but it changes persistent sidecar-file and backup/restore considerations. Measure realistic concurrent web, Discord and background activity first.

Capture query plans and latency for conversation listing, recent-message retrieval, memory listing, document listing and FTS5 search. Add indexes only when query plans and representative data show a benefit; extra indexes increase write amplification and database size. Any journal-mode change needs concurrent-writer, process-restart, backup and restore tests.

### 4. Reuse outbound HTTP connection pools only where it matters

The SearXNG and Pterodactyl adapters currently create short-lived clients for operations; webpage retrieval creates a bounded session per page. A lifespan-managed client could reduce TLS and TCP setup for repeated use, but must have explicit shutdown, strict timeouts, connection limits, no environment-proxy trust, redirect policy and tests proving credentials never cross origins. Measure request volume and connection setup cost before introducing shared state.

### 5. Coordinate background work with inference

The model generation lock already serialises local inference requests. Future diagnostics, customer-server polling, knowledge indexing and backup scheduling should use bounded queues, per-customer fairness, backoff and workload priorities. Heavy CPU or disk work should yield to active inference where practical. Preserve the adaptive incident-priority and staggered polling design; do not create a tight polling loop.

### 6. Keep resource telemetry truthful

Keep startup CPU allocation separate from live usage. Diagnostics should report current cgroup memory when available, clearly distinguish limits from usage, and tolerate missing cgroup files. Do not silently lower the configured model or context based on a transient reading; surface warnings and let an administrator choose policy.

## Acceptance gates

For every optimisation:

1. Record a baseline and the exact test environment.
2. Make one class of change at a time.
3. Run the full Python tests, container build/smoke test and all static-analysis workflows.
4. Add regression tests for changed behaviour and feature combinations.
5. Compare idle and representative peak CPU/RAM, image size, startup time and request latency.
6. Verify tenant isolation, credential handling, backup/restore and rollback remain unchanged.
7. Keep the change behind a pull request until all checks pass; do not deploy it to the existing game server.

## First measured experiment

The highest-value first experiment is a dependency-footprint comparison: build the current image, then a disposable prototype with optional document and remote-backup dependencies separated. Compare image size and cold-start time, and run the full feature matrix. Do not remove a library from the default image until the prototype proves that feature gating is clear and reversible.
