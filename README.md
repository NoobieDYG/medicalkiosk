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
| `backend/app/main.py` | FastAPI app, CORS, router registration, startup configuration validation |
| `backend/config.py` | Centralized environment settings and fail-closed validation |
| `backend/llm/` | Provider-neutral LLM gateway, policies, Ollama/Gemini adapters |
| `backend/triage/` | Conversation orchestration, prompts, actions, events, sessions, HTTP/WebSocket routes, voice |
| `backend/patient/`, `backend/doctor/`, `backend/routing/` | Hospital-scoped patient/doctor operations and department routing |
| `backend/databases/` | SQLAlchemy models and database/Redis clients |
| `backend/dashboard/` | Doctor authentication, visit/token APIs, slips |
| `backend/tests/` | Backend unit tests |
| `frontend/kiosk-react-porj/` | React kiosk UI and doctor dashboard |
| `implementation.md` | Implementation plan, phase status, and remaining work |
| `docs/CONFIGURATION.md` | Reference for every environment variable |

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
