# Operations, Deployment, and Incident Response

This document covers the non-development operational requirements from `implementation.md` Phase 10. It assumes the privacy-first defaults (`LLM_LOCAL_ONLY=true`, local speech models, self-hosted PostgreSQL/Redis/Ollama).

## Deployment profiles

### 1. Development

- `docker compose up -d` provides PostgreSQL 16 + pgvector, Redis 7, and Ollama on loopback ports.
- Copy `.env.example` to `.env`, fill placeholders, run migrations, then start `uvicorn app.main:app --reload` and `npm run dev`.
- Synthetic patients and synthetic audio only.

### 2. Single-hospital production (recommended baseline)

- One private hospital network; the kiosk, dashboard, API, PostgreSQL, Redis, and the local model host never need outbound internet access.
- Terminate TLS at a reverse proxy in front of the API and WebSocket endpoint. Use `wss://` and `https://`; set `CORS_ORIGINS` to the exact kiosk/dashboard origins.
- Run API workers under a process supervisor; set `REQUIRE_KIOSK_AUTH=true`, a strong `KIOSK_SHARED_SECRET`, and 32+ character `JWT_SECRET`/`SESSION_SECRET` injected from a secret store or environment, never a committed file.
- Keep `SQL_ECHO=false`, `LLM_LOCAL_ONLY=true`, and logs/metrics inside the trusted network.
- Restrict database/Redis/model ports to the API host; use encrypted disks.

### 3. Multi-kiosk hospital

- Shared API/Redis/PostgreSQL with each kiosk given a unique `kiosk_id`. The kiosk connects to `/api/v1/triage/ws/kiosk/{hospital_id}/{kiosk_id}` using its provisioned IDs.
- Share login lockouts through Redis (`LOGIN_REDIS_LIMIT=true`); do not disable Redis in multi-worker deployments.
- Give each kiosk a distinct device identity/network segment where possible; rotate `KIOSK_SHARED_SECRET` during maintenance windows.

### 4. High-availability deployment

- Run multiple stateless API replicas behind a load balancer. Sessions and login lockouts live in Redis, so any replica can serve any kiosk.
- Replace single-node Redis with a managed/replicated Redis deployment with persistence enabled; sessions have a 30-minute TTL and can be lost on failover (patients may need to restart intake), so prioritize availability and keep Redis on the private network.
- Use PostgreSQL streaming replication or managed PostgreSQL with tested PITR. Keep `pgvector` available on all replicas.
- Use a local model pool behind a hospital-controlled load balancer for Ollama; pin the model name and verify it matches the same digest on every node.
- Readiness (`GET /ready`) must pass on a replica before the load balancer sends traffic.

## Health, readiness, and metrics

- `GET /health` — liveness plus component details (database, Redis, model host reachability, local voice model availability). Never exposes secrets.
- `GET /ready` — returns 503 unless database, Redis, and the configured model provider are reachable. Use for load-balancer readiness and deployment gates.
- `GET /metrics` — Prometheus text format with bounded labels only (method, route template, status class). Includes request latency sums/counts, token issuance, session completion, and emergency escalation counters. Restrict scrape access to the trusted monitoring network (never expose publicly). No PHI is placed in labels; request logs use route templates and IDs only.
- Every response includes `X-Request-ID` and `X-Correlation-ID`. Use these to correlate a kiosk report with redacted logs.

## Backups and restore

- Run `cd backend && poetry run python -m databases.backup backup --output-dir /secure/backups` on a schedule (for example hourly WAL/continuous archiving plus a daily logical backup). PostgreSQL backups use `pg_dump --format=custom`; SQLite development databases are copied atomically.
- Every backup writes `<file>.manifest.json` with SHA-256, format, dialect, timestamp, and size. Verify with `python -m databases.backup verify <file>`.
- Restore with `python -m databases.backup restore <file>` against the target `DATABASE_URL`; restore verifies the manifest checksum and rejects tampered or manifest-less files. SQLite restores also run `PRAGMA integrity_check`.
- **Restore test (required before go-live and after every schema change):**
  1. Provision an empty scratch database (never restore directly over production as a test).
  2. Point `DATABASE_URL` at the scratch database.
  3. Run `python -m databases.migrate upgrade` only if starting empty, then `python -m databases.backup restore <latest-backup>` (for a fresh backup, restore into an empty database created for the backup).
  4. Run `python -m databases.migrate status`, verify expected row counts and `GET /ready` from an API instance pointed at the scratch DB, then destroy the scratch database.
- Backups contain PHI: encrypt at rest, encrypt in transit, restrict access, and apply the same retention/deletion policy as the database. Document backup locations in the hospital's asset register.

## Model pinning and upgrades

- Local LLM: set `OLLAMA_MODEL` to an explicit tag and record the model digest (`ollama show <model>` / `ollama list`) in the deployment record. Do not use floating `latest` tags in production.
- Local speech models: pin `WHISPER_MODEL_SIZE` (default `base`) and set `PIPER_MODEL_SHA256` to the SHA-256 of `backend/models/en_US-lessac-medium.onnx`. At startup the backend refuses to start if the configured checksum does not match the installed Piper model.
- Export the current pinned inventory and checksums: `cd backend && poetry run python -m app.model_manifest` (sanitized; no secrets or patient data). `python -m app.config_export` also includes the model manifest and safe configuration for change review.
- **Controlled upgrade:** download/install the new model in a staging environment, generate/record its checksum and digest, run the unit suite plus `python -m unittest tests.test_clinical_safety_eval -v` and a synthetic end-to-end intake, then update env values on one API replica, watch `/ready` and `/metrics`, and roll out. **Rollback:** restore the previous env values/model files and restart replicas; because models are stateless and pinned by tag/digest, no database migration is needed. Keep the previous model files available for rollback.

## Configuration export

- `cd backend && poetry run python -m app.config_export` prints JSON containing installation ID, policy flags, connection endpoints with password/userinfo removed, secret *presence* booleans, auth/retention values, and model checksums. It never prints passwords, JWT/session/kiosk secrets, or provider API keys.
- Review exported config in change tickets; store it in access-controlled documentation only.

## Incident response runbook

### Suspected PHI exposure (logs, model provider, or backup)

1. **Contain:** disable the affected kiosk/dashboard route or replica at the load balancer, revoke the kiosk shared secret and staff refresh tokens (`POST /api/v1/auth/logout` or rotate `JWT_SECRET` to invalidate all access tokens), and remove any external provider credentials if `LLM_LOCAL_ONLY=false` was involved.
2. **Preserve evidence:** copy redacted logs/metrics and audit_logs rows to restricted storage; do not edit audit records.
3. **Assess:** use `X-Request-ID`/`X-Correlation-ID`, audit log actions (`auth.*`, `visit.viewed`, `visit.slip_updated`, `token.issued`, `public_slip.viewed`), and provider audit records to determine which patients/visits were affected.
4. **Notify:** follow the hospital's legal/regulatory breach-notification timeline and privacy officer instructions. Report security bugs privately per `SECURITY.md`.
5. **Recover:** rotate all secrets, restore from a verified backup if data integrity is in doubt, and confirm `/ready` plus synthetic intake before restoring traffic.

### Emergency escalation spike or model outage

- A spike in `kiosk_emergency_escalations_total` is expected after an incident affecting many arrivals; confirm staff awareness and do not suppress the escalation path. If escalations are caused by model misclassification, switch `LLM_PROVIDER`/`OLLAMA_MODEL` to the last pinned known-good model and roll back.
- If `/ready` reports the model provider unreachable, triage continues using deterministic fallback for turn analysis; check the local Ollama service and restart it. If Redis is down, sessions fall back in-process on a single worker (patients may need to stay on the same worker); confirm alerting and restore Redis before scaling traffic.

### Unauthorized access attempt / brute force

- Failed-login lockouts are logged as `auth.login_failed` audit events and counted by the shared Redis limiter; repeated 429s indicate the lockout is working. Review `audit_logs` for unusual `actor_type`/`action` patterns and block the source at the network edge if needed. Reuse of a rotated refresh token already revokes that staff member's token family and records `auth.refresh_reuse_detected`; require a password reset and re-login.

### Data retention or deletion request

- Run `cd backend && poetry run python -m databases.retention` first (dry run), inspect candidate counts, then schedule/execute `--apply` per hospital policy. Conversations, completed-visit intake summaries, and audit logs are governed by `RETENTION_*_DAYS`; backups expire under the same policy.

## Network and physical security checklist

- HTTPS/WSS only; strict `CORS_ORIGINS`; WebSocket handshakes with browser `Origin` outside the allowlist are rejected.
- Deny outbound egress in local-only deployments; keep provider API keys out of the browser and repository.
- Place kiosks in supervised areas, disable unused USB ports, use kiosk-mode/auto-lock, and wipe local browser storage between patients. The frontend stores no transcripts in browser storage and clears React state on session end.
- Document kiosk reset/disposal: wipe browser profile, revoke `kiosk_id`/shared secret, remove device certificates.
