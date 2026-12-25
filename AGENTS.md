# Agent Guide

Compact, repo-specific instructions. Trust executable sources (`pyproject.toml`, `package.json`, code) over prose docs when they conflict.

## Layout (non-obvious bits)

- Backend: FastAPI in `backend/`, entrypoint `backend/app/main.py` (`uvicorn app.main:app`). No package build (`package-mode = false`); run commands from `backend/` with `PYTHONPATH=.` semantics via Poetry.
- Frontend: React 19 + Vite 8 in `frontend/kiosk-react-porj/` — the `porj` typo is the real directory name; do not rename. Two apps in one bundle: kiosk (`src/components/AssistantShell`, `src/hooks/useVoiceSession.js`, `src/state/sessionMachine.js`) and doctor dashboard (`src/dashboard/`).
- No CI workflows, no `opencode.json`, no typecheck/formatter config in-repo. Verification = backend unittest suite + frontend `lint`/`build`.

## Commands

```bash
# Services (Postgres pgvector, Redis, Ollama) — loopback only
docker compose up -d
docker compose exec ollama ollama pull llama3.2:3b

# Backend (requires Python >=3.14 per pyproject.toml)
cd backend && poetry install
poetry run python -m databases.migrate upgrade
poetry run uvicorn app.main:app --reload --port 8000

# Tests — single file/class/method
poetry run python -m unittest discover -s tests -p "test_*.py"
poetry run python -m unittest tests.test_clinical_safety_eval
poetry run python -m unittest tests.test_dashboard_http.DashboardHttpTests.test_login_refresh_rotation_reuse_detection_and_logout

# Frontend
cd frontend/kiosk-react-porj && npm install
npm run dev        # port 5173
npm run lint       # oxlint; exits 0 with 1 pre-existing warning (AuthContext fast-refresh export)
npm run build
```

Local-machine gotcha: this Mac has Python 3.12, so Poetry cannot create the env. Tests were run in a temp venv with minimal deps (`sqlalchemy pgvector python-dotenv fastapi redis httpx PyJWT bcrypt==4.2.1 psycopg2-binary`) via:

```bash
cd backend && DATABASE_URL=sqlite:///:memory: JWT_SECRET=<32+ chars> PYTHONPATH=. <venv>/bin/python -m unittest discover -s tests -p "test_*.py"
```

Expected noise: warnings like “Redis unavailable during login rate-limit lookup” when no Redis is running (in-process fallback). Default suite = 97 tests (93 pass, 4 real-service skipped).

## Env loading (gotchas)

- Root `.env` is the source (git-ignored, `chmod 600`); `.env.example` is the template. See `docs/CONFIGURATION.md` for every variable.
- Backend `config.py` reads `os.environ` at import time. `load_dotenv()` in `databases/db.py` walks up from `backend/`, but safest is to source it: `set -a; source ../.env; set +a` before `uvicorn`, or use `uvicorn --env-file ../.env`.
- Vite does **not** read the repo-root `.env`. Source it into the shell before `npm run dev`, or put `VITE_*` values in `frontend/kiosk-react-porj/.env.local`.
- Browser WebSocket clients cannot send `X-Kiosk-Secret`. For browser E2E keep `REQUIRE_KIOSK_AUTH=false` **and** `KIOSK_SHARED_SECRET=` empty (a configured secret is enforced even when REQUIRE is false). Scripted WS clients can send the header and enable auth.
- `JWT_SECRET`/`SESSION_SECRET` must be ≥32 chars (fail-closed startup). Empty optional values (`PIPER_MODEL_SHA256=`, `SESSION_SECRET=`) are treated as unset.
- `GET /ready` returns 503 unless DB + Redis + model provider are all reachable — with `GEMINI_API_KEY=` empty and `LLM_PROVIDER=gemini`, expect 503 + deterministic fallback at runtime, not a startup failure.

## Architecture guardrails

- **Product boundary:** intake/routing/queue only. The LLM must never diagnose, prescribe, expose another patient’s data, or issue a token. Emergency detection is deterministic and runs **before** any LLM call (`triage/agent.py: detect_emergency`, `logic.py` escalates and halts).
- **LLM gateway only:** triage code imports `backend/llm/` (`complete_text`/`complete_structured`), never a provider SDK. `LLM_LOCAL_ONLY=true` rejects external providers at config and request time — never bypass it with direct calls. Validate all model output (`normalize_analysis`, `triage/actions.py`) before applying to state. Provider failure → deterministic fallback with retry cooldown.
- **Versioned API only:** everything public lives under `/api/v1`; unversioned legacy routes were removed. `backend/triage/protocol.py` owns `API_VERSION`/`API_PREFIX` and envelopes — every JSON/WS payload carries `"api_version":"v1"`. A breaking change needs a version bump plus frontend update together. Frontend `doctorApi.js` already prefixes `/api/v1` (and won’t double it if `VITE_API_BASE_URL` ends with `/api/v1`).
- **Tenant scoping:** single-hospital install (`HOSPITAL_ID`), but scope every patient/doctor/visit/queue query by `hospital_id` anyway. Never trust client-supplied `hospital_id`; WS rejects unknown hospital installations.
- **Typed conversation state:** freeze/derive state via `ConversationState`/`PatientFacts`/`SymptomFacts` in `triage/state.py`; orchestration in `logic.py` converts the stored dict session to typed state and serializes back only at the storage boundary. Corrections append events (`triage/events.py`) — never rewrite history.
- **Voice stays local:** STT = faster-whisper (lazy singleton, `WHISPER_MODEL_SIZE`, CPU int8; audio written to temp `.webm`, deleted in `finally`). TTS = Piper local model `backend/models/en_US-lessac-medium.onnx` (optional `PIPER_MODEL_SHA256` verified at startup, fail-closed). Imports are lazy so the app boots without voice libs, but voice calls then fail → text fallback. TTS failure never blocks the turn; transcription failure prompts retry/type.
- **Frontend session hygiene:** kiosk patient data (transcript, doctor list, session id) lives only in React state — never `localStorage`/`sessionStorage`. It is cleared on reset, disconnect, token issued, and unexpected socket close. Doctor cards tolerate missing `specialty`/`available`/`next_slot`; doctor ids are compared strictly, so keep ids numeric end-to-end.

## Database & sessions

- Migrations are a dependency-free runner (`backend/databases/migrate.py`): `python -m databases.migrate upgrade|status|stamp`. Add numbered modules in `backend/databases/migrations/` (`revision`, `down_revision`, `name`, `upgrade(connection)`); **never edit an applied migration** (`0001`–`0004` exist). DDL must work on PostgreSQL **and** SQLite (use dialect branches; SQLite uses unique indexes where PG uses constraints). Legacy dev DBs: `stamp 0001` then `upgrade`. Do not use `create_all` for schema changes.
- Queue tokens: unique `(hospital_id, service_date, token_number)`, allocated under a PG advisory lock per hospital+service date.
- Sessions: Redis store with in-process fallback (`triage/session.py`); login lockout is Redis-shared (`LOGIN_REDIS_LIMIT=true`) with in-process fallback. `LoginRateLimiter.reset()` also clears prefixed Redis keys — needed for test isolation when Redis is up.
- Retention CLI is dry-run by default: `python -m databases.retention` then `--apply`. Backup/restore: `python -m databases.backup backup|restore|verify` (SHA-256 manifests; restore refuses tampered files).

## Observability & secrets

- `backend/app/observability.py`: `X-Request-ID`/`X-Correlation-ID` middleware (safe-id validation, generated otherwise), one structured JSON log line per request (method, route template, status, duration, IDs only — no query/body/PHI). Log redaction (`backend/log_redaction.py`) installs at startup.
- Endpoints: `GET /health` (liveness + component details), `GET /ready` (503 unless DB+Redis+model ok), `GET /metrics` (Prometheus text, bounded labels only — never PHI). Restrict scraping to the trusted network.
- Sanitized config export: `python -m app.config_export` — presence booleans only, never secret values. Model inventory/checksums: `python -m app.model_manifest`.
- Synthetic patients/audio only. Never commit real PHI, recordings, credentials, or provider keys. See `SECURITY.md` for reporting.

## Testing specifics

- Real-service suite `backend/tests/test_real_services_integration.py` is gated: `RUN_REAL_SERVICE_TESTS=1` with a **disposable** PostgreSQL `DATABASE_URL`. It passed 4/4 against Compose PG16+Redis7; the Ollama `/api/tags` probe used a stub because the Ollama image/model pull hadn’t completed — a real-Ollama smoke run is still optional.
- Changing prompts, fallback parsing, or emergency rules ⇒ run `python -m unittest tests.test_clinical_safety_eval` (thresholds: emergency recall 1.0, false-escalation 0, unsafe responses 0).
- Changing schema or backup/restore code ⇒ add a restore test. Dashboard HTTP behavior (login/refresh rotation/reuse/logout/brute-force lockout) is covered in `test_dashboard_http.py` via `TestClient` + dependency-overridden SQLite.

## Agent workflow in this repo

- Issues live in GitHub Issues via `gh` — see `docs/agents/issue-tracker.md` (verify target repo with `gh repo view` before first create in a fork).
- Triage labels: `docs/agents/triage-labels.md`.
- Domain docs: `docs/agents/domain.md` (`GLOSSARY.md`/`docs/adr/` may not exist yet — proceed silently if absent).
- When behavior/config/phase status changes, update `implementation.md` (Progress), `docs/CONFIGURATION.md`, and `HANDOFF.md`. Ops changes go in `docs/OPERATIONS.md`.
- Current worktree tip is `2b059d8`; the large Phase 6–10 change set is still uncommitted — check `git status` before assuming anything is pushed.
