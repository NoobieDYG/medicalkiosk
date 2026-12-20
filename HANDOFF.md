# Handoff Status

## Current state (branch `master`)
- **Foundation complete:** provider-neutral LLM gateway (`backend/llm/`) with Ollama + Gemini, local-only policy, config validation, tenant scoping (`HOSPITAL_ID`), queue token allocation by hospital + service date.
- **Phase 0 docs/tooling:** `README.md`, `.env.example`, `SECURITY.md`, `CONTRIBUTING.md`, `docs/CONFIGURATION.md`, `docker-compose.yml`.
- **Migrations:** dependency-free runner `backend/databases/migrate.py`; revisions `0001_baseline`, `0002_tenant_and_queue_hardening`, `0003_roles_and_audit_logs`. Commands: `python -m databases.migrate upgrade|status|stamp`.
- **Retention:** `python -m databases.retention` (dry-run default; `--apply`) purges old conversations, redacts completed-visit intake summaries, purges old audit logs. Env: `RETENTION_*_DAYS`.
- **Auth/audit:** staff roles (`doctor`, `receptionist`, `hospital_admin`, `security_auditor`), role/hospital JWT claims (60m default, secret >=32 chars), `require_roles`, failed-login lockout, audit events (`dashboard/audit.py`) across login/visit/slip/public-slip/token issuance.
- **Typed conversation model:** immutable `ConversationEvent` + frozen typed `ConversationState`/`PatientFacts`/`SymptomFacts`/`DoctorOption`; dict adapter still used by `triage/logic.py`.
- **Log redaction:** startup-installed filter (`backend/log_redaction.py`) for phones, emails, tokens, secrets, JSON PHI fields, exception tracebacks.
- **Tests/verification:** 54 backend tests pass; `compileall` passes; frontend `npm run build` passes.

## Verification environment caveat
- `pyproject.toml` requires Python `>=3.14`; local machine has Python 3.12.0, so Poetry cannot create/run an env.
- Tests were run in a temp venv with minimal deps (`sqlalchemy`, `pgvector`, `python-dotenv`, `fastapi`, `redis`, `httpx`, `PyJWT`, `bcrypt==4.2.1`) from:
  `cd backend && DATABASE_URL=sqlite:///:memory: PYTHONPATH=. <venv>/bin/python -m unittest discover -s tests -p "test_*.py"`
- Nothing has been run against real PostgreSQL or Redis yet. Existing pre-migration dev DBs need `python -m databases.migrate stamp 0001` then `upgrade` (or recreate).

## What failed / was tried
- `triage/prompts.py` called undefined `_call_gemini` after gateway migration; fixed to `_call_llm` and let provider errors propagate to deterministic fallback.
- Azure embeddings bypassed local-only mode; now fail closed (`LLMPolicyError`) with default General Medicine fallback in `icd_routing.py`.
- Ollama adapter sent empty `format` for text calls; now only sends schema when present.
- Frontend `App.jsx` imported missing `./doctor/...`; fixed to `./dashboard/...`.
- Tried adding Alembic via `poetry add --lock`; failed because Poetry could not find Python >=3.14. Replaced with the dependency-free SQLAlchemy migration runner.
- `bcrypt` latest failed to build on local Python 3.12; temp venv used binary `bcrypt==4.2.1` (repo itself unchanged).
- Legacy `hospital_id or 1` fallbacks and `create_all` init removed; model default uses configured `HOSPITAL_ID`.
- Emergency scan moved before LLM analysis; emergency stage halts routing and records escalation.

## Next steps (priority order)
1. Version API under `/api/v1` and update frontend protocol/state machine; add visible text fallback and emergency UI treatment.
2. Structured request/correlation-ID logging + metrics/health checks (DB, Redis, model provider, STT/TTS) without PHI labels.
3. Refresh-token rotation + Redis-backed shared login limiter for multi-worker deployments.
4. Migrate `triage/logic.py` fully from dict state to typed `ConversationState`/immutable events.
5. End-to-end HTTP + WebSocket tests against real PostgreSQL and Redis (and Ollama/local provider).
6. Remaining hardening: dashboard lockout tests at HTTP layer, audit coverage review, backups/restore/runbook docs, optional OpenAI-compatible/Anthropic adapters behind explicit policy.

## Key files
- Config/startup: `backend/config.py`, `backend/app/main.py`, `backend/log_redaction.py`
- Triage: `backend/triage/{logic,agent,prompts,events,state,actions,router,ws_router}.py`
- DB: `backend/databases/{models,db,migrate,retention}.py`, `backend/databases/migrations/`
- Auth/audit: `backend/dashboard/{auth,routes_doctor,routes_slip,slip,audit}.py`
- Plan/progress: `implementation.md` (Progress section is current)
