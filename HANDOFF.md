# Handoff Status

## Current state (branch `master`, uncommitted work on top of `2b059d8`)
- **All implementation phases (0–10) plus the OPD slip printing flow (Phase 11) are implemented.** Remaining work is browser print verification, release hardening, and commit.
- **Typed orchestration complete:** `triage/logic.py` now converts sessions to frozen `ConversationState` and runs all turn logic through immutable typed updates (`dataclasses.replace`), serializing to the dict session envelope only at storage boundaries. Emits allowlisted events for department recommendation, doctor option presentation, and doctor selection.
- **Versioned contract only:** public API is `/api/v1` (`triage/*`, `triage/ws/kiosk/...`, `auth/*`, `doctor/*`). Deprecated unversioned `/triage/*` and `/ws/kiosk/*` aliases were removed; legacy `slip/{id}` returns `410 Gone`. Browser WebSocket `Origin` must be in `CORS_ORIGINS`; signed session tokens are bound to `HOSPITAL_ID`.
- **Auth:** login returns short-lived access token + rotating hashed refresh token (`0004_refresh_tokens.py`); refresh rotation with reuse detection/family revocation; logout/password-change revocation; Redis-shared failed-login lockouts (`LOGIN_REDIS_LIMIT=true`) with in-process fallback.
- **Observability:** `backend/app/observability.py` request/correlation IDs, structured request logs (no query/body/PHI), `GET /health`, `GET /ready` (503 unless DB+Redis+model provider ready), `GET /metrics` (Prometheus, bounded labels).
- **Safety/security tests:** prompt-injection isolation, oversized/malformed inputs, session mismatch, WS origin, tenant isolation, brute force, log redaction, local-only enforcement; synthetic clinical-safety eval fixture (`tests/fixtures/clinical_safety_cases.json`, `test_clinical_safety_eval.py`).
- **Ops tooling/docs:** model pinning (`WHISPER_MODEL_SIZE`, optional `PIPER_MODEL_SHA256` verified at startup, `app.model_manifest`), sanitized config export (`python -m app.config_export`), checksummed backup/restore (`python -m databases.backup backup|restore|verify`), and `docs/OPERATIONS.md` (deployment profiles, backup/restore test, model upgrade/rollback, incident-response runbook).
- **Verification:** 97 local tests = 93 pass + 4 real-service tests skipped by default; `compileall` passes; frontend `npm run build` passes; `npm run lint` exits 0 with one pre-existing warning (`AuthContext` fast-refresh export).
- **Real-service integration suite:** `backend/tests/test_real_services_integration.py` (gated by `RUN_REAL_SERVICE_TESTS=1`) passed 4/4 against Docker Compose PostgreSQL 16 (pgvector) and Redis 7: PostgreSQL migrations, Redis session storage/TTL, health/readiness/metrics, full HTTP intake finalization, concurrent token allocation, and versioned WebSocket emergency flow. Docker Compose was brought up, tested, then stopped. The model-host `/api/tags` probe used a tiny local stub because the Ollama image/model pull was not completed; `ollama pull llama3.2:3b` and a real-Ollama smoke run are optional follow-ups.

## Verification environment caveat
- `pyproject.toml` requires Python `>=3.14`; local machine has Python 3.12.0, so Poetry env cannot be created here. Temp venv: `/private/var/folders/bj/r0vb206x7zzdbk3tjrtm1whw0000gn/T/mk_test_venv` with minimal deps (`sqlalchemy`, `pgvector`, `python-dotenv`, `fastapi`, `redis`, `httpx`, `PyJWT`, `bcrypt==4.2.1`).
- Local suite command: `cd backend && DATABASE_URL=sqlite:///:memory: JWT_SECRET=test-jwt-secret-that-is-at-least-32-chars PYTHONPATH=. <venv>/bin/python -m unittest discover -s tests -p "test_*.py"`.
- Legacy dev DBs need `python -m databases.migrate stamp 0001` then `upgrade` (applies through `0004_refresh_tokens`).

## What failed / was tried
- Earlier: undefined `_call_gemini` fixed to gateway `_call_llm`; Azure embeddings bypassed local-only (now fail closed); Alembic via Poetry failed on Python >=3.14 (replaced with dependency-free migration runner); latest `bcrypt` failed to build on Python 3.12 (temp venv uses binary `bcrypt==4.2.1`); `create_all`/legacy `hospital_id or 1` removed.
- `voice.py` imported `faster_whisper`/`piper` eagerly (lazy imports now). Migration `0004` FK to `doctors` failed in standalone migration metadata on SQLite; dropped FK in migration (ORM model retains it).
- Signed session token bug: `/api/v1/triage/start` previously issued `hospital_id=None` tokens that always failed verification when state had hospital ID; fixed to bind configured `HOSPITAL_ID`.
- Docker daemon initially not running; started Docker Desktop and `docker compose up -d --wait postgres redis` succeeded. Temp venv lacked `psycopg2`; installed `psycopg2-binary` in the temp venv only (repo dependencies unchanged). `ollama/ollama` image pull did not complete; the readiness model-host probe was exercised with a minimal `/api/tags` HTTP stub.
- Redis-backed login limiter affected test isolation once local Redis became reachable; `LoginRateLimiter.reset()` now clears prefixed Redis keys too (via `scan_iter`), and tests pass with Redis both up and down.

## E2E verification (2026-12-21)

- Ran against local Docker Compose PostgreSQL 16 + Redis 7 with Gemini (`GEMINI_MODEL=gemini-3.5-flash-lite`). All synthetic.
- HTTP `/api/v1` flow passed with signed session token: intake through doctor selection, `/end`, token issued, Redis session deleted, `token.issued` audit row written.
- WebSocket voice flow passed end to end using simulated audio: Piper synthesized patient utterances → binary WS frames → faster-whisper STT → real Gemini turn analysis → backend routing/doctor selection → Piper WAV replies (binary frames) → confirmation → `token_issued` (token 4, visit 7). ~7–10 s per voice turn on CPU.
- Voice emergency passed: “I have chest pain and cannot breathe” produced `emergency_escalation` with staff alert action and no doctor options/confirm. Silent audio returned the recoverable “I did not catch that” error.
- Bugs found and fixed during E2E:
  - `triage/voice.py` called old Piper API (`voice.synthesize(text, wav_file)`), producing 44-byte empty WAVs with piper-tts 1.9.2. Now uses `voice.synthesize_wav(text, wav_file)` when available; TTS produces real audio (30–400 KB per reply).
  - `GEMINI_MODEL` default `gemini-3.5-flash` returned 503 high-demand from Gemini; switched default to working `gemini-3.5-flash-lite` in `.env`, `.env.example`, `backend/llm/providers/gemini.py`, and `docs/CONFIGURATION.md`. `.env` also had unquoted `CLINIC_NAME`/`CLINIC_ADDRESS` with spaces that broke shell `source`; quoted.
  - Temp venv needed `av==16.0.1` (av 19.1.0 removed/omitted `metadata_errors` expected by faster-whisper 1.2.1) and `HF_HUB_DISABLE_XET=1` for the Whisper model download. These are local temp-venv notes, not repo dependency changes yet.
- Observation: routing still logs “Embedding routing unavailable; using default department” because `AZURE_OPENAI_*` embeddings are unset; it falls back to General Medicine as designed.

## Next steps
1. Optional real-Ollama smoke check: `docker compose up -d`, `docker compose exec ollama ollama pull llama3.2:3b`, then rerun `RUN_REAL_SERVICE_TESTS=1` suite with PostgreSQL/Redis/Ollama envs.
2. Optionally add provider-timeout and Redis-outage tests against real services (unit fallbacks exist).
3. Commit and push the completed phase work (ensure the untracked `AGENTS.md`/`docs/agents/` files are intentionally included or ignored; they were not created by this phase).
4. Release checklist: confirm frontend build in CI, run backup/restore test on a scratch PostgreSQL database, pin `PIPER_MODEL_SHA256`/`OLLAMA_MODEL` in deployment env, scrape `/ready` and `/metrics` from trusted network only.
5. OPD slip print verification: complete a synthetic visit in the dashboard and click **Print slip**; confirm the print preview shows only the A5 slip (clinic header, patient details, diagnosis, follow-ups, prescription) with no dashboard chrome, then hand the printed copy to the patient.

## Key files
- Config/startup/ops: `backend/config.py`, `backend/app/{main,observability,model_manifest,config_export}.py`, `backend/log_redaction.py`, `docs/OPERATIONS.md`
- Protocol/triage: `backend/triage/{protocol,router,ws_router,schemas,logic,agent,prompts,events,state,actions,session,security,voice}.py`
- DB/backup: `backend/databases/{models,db,migrate,retention,redis_client,backup}.py`, `backend/databases/migrations/` (`0001`–`0004`)
- Auth/audit: `backend/dashboard/{auth,routes_doctor,routes_slip,slip,audit,queue_bus,ws_queue}.py`
- Frontend: `frontend/kiosk-react-porj/src/{lib/websocket.js,hooks/useVoiceSession.js,state/sessionMachine.js,screens/Conversation/*,components/AssistantShell/*,dashboard/doctorApi.js,dashboard/queueSocket.js,dashboard/AuthContext.jsx,dashboard/VisitPage.jsx,dashboard/doctor.css,screens/TokenDisplay/*}`
- Docs: `implementation.md`, `docs/CONFIGURATION.md`, `docs/OPERATIONS.md`, `README.md`, `SECURITY.md`, `CONTRIBUTING.md`

## OPD slip printing flow (implemented, uncommitted)

- The earlier document-link/delivery implementation was removed: `backend/documents/`, migration `0005_opd_documents.py`, document models, public document routes, kiosk channel-binding routes, provider webhooks, worker/retention document code, the kiosk QR binding UI, public `/d/:token` and `/d/view` pages, and their configuration variables. Legacy `GET|POST /api/v1/slip/{slip_id}` returns `410 Gone` with `Cache-Control: no-store`.
- Kiosk UI: `/` now shows the mascot on welcome, a speech-bubble conversation, doctor cards with specialty/availability, a confirmation review, and a token screen with doctor and department. Staff queue updates are live over `WS /api/v1/doctor/ws/queue` after a first-message access-token auth; token issuance and visit completion publish `token.issued` / `visit.completed` without extra PHI.
- Dashboard flow: staff sign in at `/dr/login`. Doctors and hospital admins edit slip fields (`PATCH /api/v1/doctor/visits/{id}/slip`), confirm completion (`POST /api/v1/doctor/visits/{id}/complete`), then click **Print slip** on the completed visit page. Receptionists and security auditors can review hospital-wide queues and visits in read-only mode. `window.print()` opens the browser print dialog; the `@media print` stylesheet in `dashboard/doctor.css` hides dashboard chrome and prints only the `OpdSlip` preview on an A5 page with 12 mm margins. The doctor hands the printed slip to the patient. Logout now calls `POST /api/v1/auth/logout` so the refresh token is revoked.
- Completed visits are read-only (slip PATCH returns 409 after completion). No delivery service, worker, public URL, messaging provider, PDF renderer, or new database migration is needed; existing `CLINIC_NAME`, `CLINIC_ADDRESS`, and `CLINIC_PHONE` feed the printed header.
- Verification: added `test_doctor_completes_and_loads_slip_for_printing` in `backend/tests/test_dashboard_http.py` (save → complete → GET slip for print, queue completed, post-completion 409, removed public/kiosk routes 404). Full default suite: 97 tests (93 pass + 4 real-service skipped). Frontend `npm run lint` exits 0 with one pre-existing `AuthContext` warning; `npm run build` passes.
- Docs/config updated: `.env.example`, `docs/CONFIGURATION.md`, `implementation.md`, `HANDOFF.md`; obsolete OPD specification and delivery operations notes removed.
