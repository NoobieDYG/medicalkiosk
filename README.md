# Medical Kiosk

A self-hosted, provider-neutral, privacy-first hospital kiosk for **intake, routing, and queue management**. It is **not** a diagnostic or prescribing system.

## Product boundary

The supported workflow is:

1. Greet the patient.
2. Collect symptom information.
3. Detect emergency indicators and escalate to staff.
4. Identify or register the patient.
5. Route the patient to a department.
6. Show available doctors.
7. Allow the patient to ask questions, correct information, or change doctors.
8. Confirm the final details.
9. Issue a queue token.
10. Make a factual intake summary available to the authorized doctor.
11. Show the issued token on the staff queue as soon as it is created.

The patient kiosk at `/` is a mascot-guided intake: welcome, spoken and typed conversation, doctor cards, booking confirmation, token display, and an emergency staff-handoff screen. Staff sign in at `/dr`. After a token is issued or a visit is completed, the dashboard queue updates over an authenticated staff WebSocket.

The LLM layer only extracts facts, classifies intent, answers general questions, and drafts a factual intake note. Emergency rules, validation, patient lookup, tenant scoping, doctor availability, token allocation, database writes, and final confirmation are deterministic and stay in application code. An LLM must never diagnose, prescribe, expose another patient's data, or issue a token without deterministic validation and explicit confirmation.

## Privacy and deployment modes

The default and recommended mode is **local-only**:

- `LLM_LOCAL_ONLY=true` rejects external LLM and embedding providers at configuration and request time.
- LLM calls go through the provider-neutral gateway in `backend/llm/` (Ollama by default).
- Speech recognition uses local `faster-whisper`; speech synthesis uses local Piper.
- PostgreSQL, Redis, model files, audio, and logs remain on hospital-controlled infrastructure.

External providers (for example Gemini or Azure embeddings) are optional and must be explicitly enabled with `LLM_LOCAL_ONLY=false` and administrator-provided credentials. External-provider mode means patient-derived content may leave the hospital network and requires the hospital's own legal, regulatory, retention, and vendor review.

The primary deployment target is a **single-hospital installation** with one configured `HOSPITAL_ID`. Multi-site isolation is retained as defense in depth but is not the default assumption.

## Repository layout

| Path | Responsibility |
| --- | --- |
| `backend/app/main.py` | FastAPI app, CORS, versioned router registration, startup configuration validation |
| `backend/app/observability.py` | Request/correlation ID middleware, structured request logging, `/health`, `/ready`, `/metrics` |
| `backend/config.py` | Centralized environment settings and fail-closed validation |
| `backend/llm/` | Provider-neutral LLM gateway, policies, Ollama/Gemini adapters |
| `backend/triage/` | Conversation orchestration, prompts, actions, events, sessions, versioned HTTP/WebSocket routes (`protocol.py`), voice |
| `backend/patient/`, `backend/doctor/`, `backend/routing/` | Hospital-scoped patient/doctor operations and department routing |
| `backend/databases/` | SQLAlchemy models and database/Redis clients |
| `backend/dashboard/` | Doctor authentication, rotating refresh tokens, visit/token APIs, slips, and the staff queue WebSocket |
| `backend/tests/` | Backend unit tests |
| `frontend/kiosk-react-porj/` | React kiosk UI (`/`) and staff dashboard (`/dr`) |
| `implementation.md` | Implementation plan, phase status, and remaining work |
| `docs/CONFIGURATION.md` | Reference for every environment variable, observability endpoints, and API versioning |
| `docs/OPERATIONS.md` | Deployment profiles, backups/restore, model pinning/rollback, config export, incident response runbook |

## Supported versions

- Python **3.14+** (as declared in `pyproject.toml`)
- Node.js **20.19+** or **22.12+** (required by Vite 8)
- PostgreSQL **16** with `pgvector`
- Redis **7**
- Ollama (local LLM runtime)
- Local speech models: `faster-whisper` (`base`, CPU/int8) and Piper `en_US-lessac-medium`

## Local development

Copy the environment template and replace the placeholder development values:

```bash
cp .env.example .env
```

Start PostgreSQL (with pgvector), Redis, and Ollama:

```bash
docker compose up -d
docker compose exec ollama ollama pull llama3.2:3b
```

Install and start the backend from `backend/`:

```bash
poetry install
poetry run python -m databases.migrate upgrade
poetry run uvicorn app.main:app --reload --port 8000
```

(`python -m databases.init_db` is a development convenience wrapper that runs the same migrations.)

Create a checksummed backup (see `docs/OPERATIONS.md` for restore tests):

```bash
cd backend
poetry run python -m databases.backup backup --output-dir backups
poetry run python -m databases.backup verify backups/<file>
```

Run retention cleanup as a dry run, then apply when ready:

```bash
cd backend
poetry run python -m databases.retention
poetry run python -m databases.retention --apply
```

Install and start the frontend:

```bash
cd frontend/kiosk-react-porj
npm install
npm run dev
```

Run the backend tests:

```bash
cd backend
poetry run python -m unittest discover -s tests -p "test_*.py"
```

## API and frontend contract

- Kiosk and dashboard APIs are versioned under `/api/v1`. JSON responses and WebSocket frames carry `"api_version": "v1"`.
- The kiosk connects to `WS .../api/v1/triage/ws/kiosk/{hospital_id}/{kiosk_id}` and shows a visible text fallback next to voice, with a prominent emergency screen when `emergency_escalation` is received. Doctor option cards include name, specialty, and availability. After confirmation, the token screen shows the token number, doctor, and department.
- Dashboard staff sessions use short-lived bearer access tokens plus rotating refresh tokens (`/api/v1/auth/refresh`, `/api/v1/auth/logout`).
- The staff queue connects to `WS /api/v1/doctor/ws/queue`. The browser sends `{ "api_version": "v1", "type": "auth", "access_token": "<jwt>" }` as the first message; the JWT is not placed in the URL. The socket then emits `queue.ready` and `queue.updated` (`token.issued`, `visit.completed`) with hospital, doctor, visit, and token identifiers only. The dashboard refetches `GET /api/v1/doctor/tokens` on each event and keeps a slower poll as a reconnect safety net. Redis pub/sub fans events across API workers; if Redis is unavailable, the same worker still delivers events in-process. Doctors see only their own tokens; receptionist, hospital admin, and auditor accounts still see the hospital queue.
- Operational checks: `GET /health` (liveness + component details), `GET /ready` (503 when database/Redis/model provider is unavailable), `GET /metrics` (Prometheus text, no PHI labels).
- Every response includes `X-Request-ID` / `X-Correlation-ID`; structured request logs contain only method, route template, status, latency, and IDs.

Build the frontend:

```bash
cd frontend/kiosk-react-porj
npm run build
```

## Development rules

- Use synthetic patients and synthetic audio only. Never commit real patient data, secrets, production URLs, or real recordings.
- Keep triage code importing the `backend/llm/` gateway interface, never a provider SDK.
- Never bypass `LLM_LOCAL_ONLY` with a direct outbound provider call.
- Schema changes must be delivered as versioned migrations under `backend/databases/migrations/`; do not rely on `Base.metadata.create_all`.
- See `CONTRIBUTING.md` for coding, testing, migration, and data rules, and `SECURITY.md` for reporting vulnerabilities.
