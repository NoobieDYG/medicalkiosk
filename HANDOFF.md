# Handoff Status

## Current state (branch `master`, uncommitted work on top of `2b059d8`)
- **All implementation phases (0–10) are implemented.** Remaining work is verification against live services and release hardening/commit.
- **Typed orchestration complete:** `triage/logic.py` now converts sessions to frozen `ConversationState` and runs all turn logic through immutable typed updates (`dataclasses.replace`), serializing to the dict session envelope only at storage boundaries. Emits allowlisted events for department recommendation, doctor option presentation, and doctor selection.
- **Versioned contract only:** public API is `/api/v1` (`triage/*`, `triage/ws/kiosk/...`, `auth/*`, `doctor/*`, `slip/{id}`). Deprecated unversioned `/triage/*` and `/ws/kiosk/*` aliases were removed. Browser WebSocket `Origin` must be in `CORS_ORIGINS`; signed session tokens are bound to `HOSPITAL_ID`.
- **Auth:** login returns short-lived access token + rotating hashed refresh token (`0004_refresh_tokens.py`); refresh rotation with reuse detection/family revocation; logout/password-change revocation; Redis-shared failed-login lockouts (`LOGIN_REDIS_LIMIT=true`) with in-process fallback.
- **Observability:** `backend/app/observability.py` request/correlation IDs, structured request logs (no query/body/PHI), `GET /health`, `GET /ready` (503 unless DB+Redis+model provider ready), `GET /metrics` (Prometheus, bounded labels).
- **Safety/security tests:** prompt-injection isolation, oversized/malformed inputs, session mismatch, WS origin, tenant isolation, brute force, log redaction, local-only enforcement; synthetic clinical-safety eval fixture (`tests/fixtures/clinical_safety_cases.json`, `test_clinical_safety_eval.py`).
- **Ops tooling/docs:** model pinning (`WHISPER_MODEL_SIZE`, optional `PIPER_MODEL_SHA256` verified at startup, `app.model_manifest`), sanitized config export (`python -m app.config_export`), checksummed backup/restore (`python -m databases.backup backup|restore|verify`), and `docs/OPERATIONS.md` (deployment profiles, backup/restore test, model upgrade/rollback, incident-response runbook).
- **Verification:** 93 local tests = 89 pass + 4 real-service tests skipped by default; `compileall` passes; frontend `npm run build` passes; `npm run lint` exits 0 with two pre-existing warnings (`AuthContext` fast-refresh export, unused `formatDateTime` in `VisitPage`).
- **Real-service integration suite:** `backend/tests/test_real_services_integration.py` (gated by `RUN_REAL_SERVICE_TESTS=1`) passed 4/4 against Docker Compose PostgreSQL 16 (pgvector) and Redis 7: PostgreSQL migrations, Redis session storage/TTL, health/readiness/metrics, full HTTP intake finalization, concurrent token allocation, and versioned WebSocket emergency flow. Docker Compose was brought up, tested, then stopped. The model-host `/api/tags` probe used a tiny local stub because the Ollama image/model pull was not completed; `ollama pull llama3.2:3b` and a real-Ollama smoke run are optional follow-ups.

## Verification environment caveat
- `pyproject.toml` requires Python `>=3.14`; local machine has Python 3.12.0, so Poetry env cannot be created here. Temp venv: `/private/var/folders/bj/r0vb206x7zzdbk3tjrtm1whw0000gn/T/mk_test_venv` with minimal deps (`sqlalchemy`, `pgvector`, `python-dotenv`, `fastapi`, `redis`, `httpx`, `PyJWT`, `bcrypt==4.2.1`).
- Local suite command: `cd backend && DATABASE_URL=sqlite:///:memory: JWT_SECRET=test-jwt-secret-that-is-at-least-32-chars PYTHONPATH=. <venv>/bin/python -m unittest discover -s tests -p "test_*.py"`.
- Legacy dev DBs need `python -m databases.migrate stamp 0001` then `upgrade` (applies through `0004`).

## What failed / was tried
- Earlier: undefined `_call_gemini` fixed to gateway `_call_llm`; Azure embeddings bypassed local-only (now fail closed); Alembic via Poetry failed on Python >=3.14 (replaced with dependency-free migration runner); latest `bcrypt` failed to build on Python 3.12 (temp venv uses binary `bcrypt==4.2.1`); `create_all`/legacy `hospital_id or 1` removed.
- `voice.py` imported `faster_whisper`/`piper` eagerly (lazy imports now). Migration `0004` FK to `doctors` failed in standalone migration metadata on SQLite; dropped FK in migration (ORM model retains it).
- Signed session token bug: `/api/v1/triage/start` previously issued `hospital_id=None` tokens that always failed verification when state had hospital ID; fixed to bind configured `HOSPITAL_ID`.
- Docker daemon initially not running; started Docker Desktop and `docker compose up -d --wait postgres redis` succeeded. Temp venv lacked `psycopg2`; installed `psycopg2-binary` in the temp venv only (repo dependencies unchanged). `ollama/ollama` image pull did not complete; the readiness model-host probe was exercised with a minimal `/api/tags` HTTP stub.
- Redis-backed login limiter affected test isolation once local Redis became reachable; `LoginRateLimiter.reset()` now clears prefixed Redis keys too (via `scan_iter`), and tests pass with Redis both up and down.

## Next steps
1. Optional real-Ollama smoke check: `docker compose up -d`, `docker compose exec ollama ollama pull llama3.2:3b`, then rerun `RUN_REAL_SERVICE_TESTS=1` suite with PostgreSQL/Redis/Ollama envs.
2. Optionally add provider-timeout and Redis-outage tests against real services (unit fallbacks exist).
3. Commit and push the completed phase work (ensure the untracked `AGENTS.md`/`docs/agents/` files are intentionally included or ignored; they were not created by this phase).
4. Release checklist: confirm frontend build in CI, run backup/restore test on a scratch PostgreSQL database, pin `PIPER_MODEL_SHA256`/`OLLAMA_MODEL` in deployment env, scrape `/ready` and `/metrics` from trusted network only.

## Key files
- Config/startup/ops: `backend/config.py`, `backend/app/{main,observability,model_manifest,config_export}.py`, `backend/log_redaction.py`, `docs/OPERATIONS.md`
- Protocol/triage: `backend/triage/{protocol,router,ws_router,schemas,logic,agent,prompts,events,state,actions,session,security,voice}.py`
- DB/backup: `backend/databases/{models,db,migrate,retention,redis_client,backup}.py`, `backend/databases/migrations/` (`0001`–`0004`)
- Auth/audit: `backend/dashboard/{auth,routes_doctor,routes_slip,slip,audit}.py`
- Frontend: `frontend/kiosk-react-porj/src/{lib/websocket.js,hooks/useVoiceSession.js,state/sessionMachine.js,screens/Conversation/*,components/AssistantShell/*,dashboard/doctorApi.js,dashboard/AuthContext.jsx}`
- Docs: `implementation.md`, `docs/CONFIGURATION.md`, `docs/OPERATIONS.md`, `README.md`, `SECURITY.md`, `CONTRIBUTING.md`
