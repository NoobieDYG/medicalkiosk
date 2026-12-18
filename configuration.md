# Configuration

Set backend variables in the process environment or in the root `.env` for local development. Environment variables take precedence.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLAlchemy database URL. Use PostgreSQL with pgvector for development and deployment. |
| `POSTGRES_PASSWORD` | Development Compose database password. Use the same password in `DATABASE_URL`. Encode special characters in the URL. |
| `REDIS_URL` | Redis connection URL. Defaults to `redis://127.0.0.1:6379/0`. |
| `HOSPITAL_ID` | Installation identifier. Defaults to `1`. |
| `JWT_SECRET` | Signing secret for doctor dashboard tokens. Generate a random value. |
| `SESSION_SECRET` | Optional independent signing secret for triage session tokens. |
| `CORS_ORIGINS` | Comma-separated allowed browser origins. Defaults to `http://localhost:5173`. |
| `REQUIRE_KIOSK_AUTH`, `KIOSK_SHARED_SECRET` | Enable kiosk shared-secret enforcement and supply the expected secret. Enforcement defaults to false for development. |
| `LLM_LOCAL_ONLY` | Defaults to true and restricts the conversation provider to local services. |
| `LLM_PROVIDER` | Conversation provider, default `ollama`. `gemini` requires explicit external mode. |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Defaults to `http://127.0.0.1:11434` and `llama3.2:3b`. Point to a trusted hospital-operated endpoint. |
| `LLM_TIMEOUT_SECONDS` | Ollama request timeout in seconds, default `10`. |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `TRIAGE_LLM_TIMEOUT_MS` | External Gemini credentials, model (default `gemini-3.5-flash`), and timeout in milliseconds (default `10000`). |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION` | External embedding configuration. The default API version is `2024-02-01`. |
| `WHISPER_MODEL_PATH` | Local faster-whisper model directory. Pre-stage the converted base model to enable voice input. |
| `CLINIC_NAME`, `CLINIC_ADDRESS`, `CLINIC_PHONE` | Optional clinic details displayed on slips. |
| `VITE_API_BASE_URL` | Optional dashboard API base. Uses the current origin by default. Set in the frontend environment at build time. |
| `VITE_PUBLIC_BASE_URL` | Optional public link base for the kiosk UI. Defaults to the current browser origin. Set at build time. |

Keep local model and application endpoints inside the hospital network and enforce the local-only outbound network policy at deployment. The bundled Piper voice is `en_US-lessac-medium`.

| Variable | Purpose |
|---|---|
| `APP_ENV` | Use `production` to enforce Redis and required staff, session, and device credentials. |
| `SESSION_STORE` | Defaults to `redis`. Use `memory` explicitly for disposable development sessions. |
| `SESSION_IDLE_SECONDS`, `SESSION_MAX_AGE_SECONDS` | Redis session limits. Defaults are 1800 and 7200 seconds. |
| `KIOSK_ID` | Device identifier bound to the configured kiosk credential. Defaults to 1. |
| `VITE_HOSPITAL_ID`, `VITE_KIOSK_ID` | Browser route identifiers for the installation. Defaults are 1. |
| `LLM_LOCAL_HOSTS` | Comma-separated approved hospital model hosts in addition to loopback. |
| `LLM_ALLOW_EXTERNAL_PHI` | Explicitly allow configured external services to receive patient content. Defaults to false and requires `LLM_LOCAL_ONLY=false`. External mode can send patient content outside the hospital network. |
| `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_MODEL`, `OPENAI_COMPATIBLE_API_KEY` | Settings for `openai_compatible` or `local_openai_compatible`. The base includes the API version path. External endpoints require a key. |
| `ANTHROPIC_MODEL`, `ANTHROPIC_API_KEY` | Model and credential for `LLM_PROVIDER=anthropic`. |
| `TRIAGE_URGENT_PHRASES` | Hospital-approved additions to the deterministic escalation phrases, separated by a vertical bar. |
| `TRIAGE_RETENTION_DAYS`, `SUMMARY_RETENTION_DAYS`, `ESCALATION_RETENTION_DAYS` | Optional positive retention periods for saved transcripts and events, completed-visit intake summaries, and cleared escalations. Applied when the retention command runs. |
| `REQUIRE_VOICE` | Include staged transcription and synthesis model files in readiness checks. Defaults to false. |
