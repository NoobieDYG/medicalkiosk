# Configuration Reference

All backend settings are read from environment variables. See `backend/config.py` for defaults and startup validation. Copy `.env.example` to `.env` and replace placeholders before running locally.

## Core backend

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `DATABASE_URL` | none | Yes | PostgreSQL SQLAlchemy URL, for example `postgresql+psycopg2://user:pass@host:5432/db`. Startup validation fails when missing. |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Yes | Redis URL used for triage session storage. |
| `HOSPITAL_ID` | `1` | No | Installation/organization identity for single-hospital deployments. Must be a positive integer and is applied as the default tenant for new rows. |
| `CORS_ORIGINS` | `http://localhost:5173` | No | Comma-separated allowlist of browser origins. Must not be empty. |
| `SQL_ECHO` | `false` | No | Enables SQLAlchemy SQL echo logging. Keep `false` in production to avoid leaking patient data into logs. |
| `JWT_SECRET` | none | Yes | Secret used to sign doctor dashboard access tokens. Must be at least 32 characters; startup validation fails otherwise. Falls back to `SESSION_SECRET` when unset. |
| `JWT_EXPIRY_MINUTES` | `60` | No | Staff access-token lifetime in minutes. Must be positive. |
| `REFRESH_TOKEN_EXPIRY_DAYS` | `14` | No | Lifetime of each rotating refresh token. Must be positive. Refresh tokens are stored hashed, rotated on every use, and revoked on logout or password change; reuse of a rotated token revokes the whole token family. |
| `LOGIN_MAX_ATTEMPTS` | `5` | No | Failed login attempts allowed before the account key is temporarily locked out. Must be positive. |
| `LOGIN_LOCKOUT_SECONDS` | `900` | No | Lockout duration after too many failed logins. Must be positive. |
| `LOGIN_REDIS_LIMIT` | `true` | No | When `true`, failed-login counters and lockouts are shared across API workers through Redis (`REDIS_URL`). If Redis is unavailable the limiter falls back in-process on that worker. |
| `SESSION_SECRET` | none | No | When set (minimum 32 characters), triage sessions require HMAC-signed `session_token` values bound to session, hospital, and kiosk. |
| `REQUIRE_KIOSK_AUTH` | `false` | No | When `true`, kiosk requests must provide valid kiosk credentials. Use `true` in production. |
| `KIOSK_SHARED_SECRET` | none | Conditional | Shared kiosk credential checked against `X-Kiosk-Secret`. Required when `REQUIRE_KIOSK_AUTH=true`; if configured, it is always enforced. |

## Data retention

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `RETENTION_CONVERSATION_DAYS` | `365` | No | Age in days after which `triage.conversation_json` rows are purged by `python -m databases.retention --apply`. Set `0` to disable. |
| `RETENTION_INTAKE_SUMMARY_DAYS` | `365` | No | Age in days after which completed visits have `symptom_summary` and `ai_impression` cleared. Set `0` to disable. |
| `RETENTION_AUDIT_DAYS` | `365` | No | Age in days after which audit log rows are purged by the retention job. Set `0` to disable; choose a value compatible with your hospital audit policy. |

Retention cleanup is dry-run by default and must be scheduled explicitly (for example a daily cron job) with `--apply`. Abandoned sessions expire automatically through the session TTL (`backend/triage/session.py`). Raw audio is written to a temporary file for transcription and deleted in a `finally` block; no audio is persisted by the backend.

## Local speech models

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `WHISPER_MODEL_SIZE` | `base` | No | Pinned local `faster-whisper` model size for speech recognition. |
| `PIPER_MODEL_SHA256` | none | No | Optional 64-character SHA-256 checksum for `backend/models/en_US-lessac-medium.onnx`. When set, startup fails closed if the installed Piper model does not match. |

## Provider-neutral LLM gateway

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `LLM_PROVIDER` | `ollama` | No | Active provider. Supported values: `ollama`, `gemini`. |
| `LLM_LOCAL_ONLY` | `true` | No | Recommended production default. When `true`, only local providers (`ollama`) are allowed and external LLM/embedding calls fail closed. |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | No | Base URL of the local Ollama service. |
| `OLLAMA_MODEL` | `llama3.2:3b` | No | Ollama model used for turn analysis, question answering, and intake summaries. |
| `LLM_TIMEOUT_SECONDS` | `10` | No | Timeout for Ollama requests, in seconds. |
| `GEMINI_API_KEY` | none | Conditional | Required only when `LLM_PROVIDER=gemini` and `LLM_LOCAL_ONLY=false`. Never expose to the browser. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | No | Gemini model used when the Gemini adapter is selected. |
| `TRIAGE_LLM_TIMEOUT_MS` | `10000` | No | Gemini request timeout in milliseconds. |

## External embeddings (disabled in local-only mode)

ICD embedding routing only runs on PostgreSQL and never calls an external embedding service while `LLM_LOCAL_ONLY=true`; it falls back to the deterministic default department. When external providers are explicitly enabled:

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `AZURE_OPENAI_ENDPOINT` | none | Conditional | Azure OpenAI endpoint used for ICD embeddings when external embeddings are allowed. |
| `AZURE_OPENAI_API_KEY` | none | Conditional | Azure OpenAI API key. Never expose to the browser. |
| `AZURE_OPENAI_API_VERSION` | `2024-02-01` | No | Azure OpenAI API version query parameter. |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | `text-embedding-3-small` | No | Azure embedding deployment name. |

## Clinic slip details

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `CLINIC_NAME` | empty | No | Clinic/hospital name shown on printed slips. |
| `CLINIC_ADDRESS` | empty | No | Clinic address shown on printed slips. |
| `CLINIC_PHONE` | empty | No | Clinic phone number shown on printed slips. |

## Frontend (Vite build-time variables)

| Variable | Default | Required | Description |
| --- | --- | --- | --- |
| `VITE_API_BASE_URL` | empty (same origin) | No | Backend **origin** only, for example `http://localhost:8000`. The dashboard API client automatically appends `/api/v1` (and does not double it if the value already ends with `/api/v1`). |
| `VITE_WS_URL` | `ws://localhost:8000/api/v1/triage/ws/kiosk` | No | Versioned WebSocket base URL. Hospital and kiosk IDs are appended as `/{hospital_id}/{kiosk_id}`. |
| `VITE_HOSPITAL_ID` | `1` | No | Hospital installation ID used by the kiosk WebSocket. Must match backend `HOSPITAL_ID`. |
| `VITE_KIOSK_ID` | `1` | No | Kiosk device identifier used by the kiosk WebSocket. |

## Observability endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Liveness plus component details for database, Redis, model provider reachability, and local voice model availability. Always returns 200 while the process is running. |
| `GET /ready` | Readiness. Returns 503 unless database, Redis, and the configured model provider are all available. |
| `GET /metrics` | Prometheus text exposition with bounded labels: HTTP requests by method, route template, and status class; duration sums/counts; token issuance; session completion; emergency escalation counters. Never includes patient identifiers, query strings, or request bodies. |

Operational procedures (deployment profiles, backups/restore tests, model pinning/rollback, config export, incident response) are in `docs/OPERATIONS.md`.

Every HTTP response includes `X-Request-ID` and `X-Correlation-ID` headers. Clients may supply their own safe IDs (`A-Za-z0-9._:-`, up to 128 characters); otherwise the backend generates them. One structured JSON log line (`event=http_request`) is emitted per request with method, route template, status, duration, and IDs only.

## API versioning

Public endpoints live under `/api/v1`:

- `POST /api/v1/triage/start`, `/message`, `/end`, `/session/end`
- `WS /api/v1/triage/ws/kiosk/{hospital_id}/{kiosk_id}`
- `WS /api/v1/doctor/ws/queue` — staff queue updates. The browser connects, then sends `{ "api_version": "v1", "type": "auth", "access_token": "<jwt>" }` as the first message. The socket then emits `queue.ready` and `queue.updated` events (`token.issued`, `visit.completed`) with hospital, doctor, visit, and token identifiers only.
- `POST /api/v1/auth/login`, `/refresh`, `/logout`; `GET|PATCH /api/v1/doctor/me`; `POST /api/v1/doctor/me/password`; `GET /api/v1/doctor/tokens`; `GET /api/v1/doctor/visits/{id}`; `PATCH .../slip`; `POST .../complete`
- Legacy `GET|POST /api/v1/slip/{slip_id}` returns `410 Gone`; slips are printed from the doctor dashboard and handed to the patient.

All JSON payloads carry `"api_version": "v1"`. Unversioned legacy aliases (`/triage/*`, `/ws/kiosk/...`) have been removed; clients must use `/api/v1`. Browser WebSocket handshakes with an `Origin` outside `CORS_ORIGINS` are rejected. Dashboard endpoints require `Authorization: Bearer <access_token>`; use `refresh_token` from login with `/api/v1/auth/refresh` to rotate tokens.
