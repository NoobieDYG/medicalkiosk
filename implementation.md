# Medical Kiosk Implementation Plan

This document is the implementation guide for turning the current medical kiosk prototype into a self-hosted, provider-neutral, privacy-first system that hospitals can clone and operate on their own infrastructure.

It is written so that a new developer or coding agent can understand:

- what the system should do;
- where each concern belongs;
- which files currently implement the concern;
- what must change;
- how to validate the change;
- what must not be trusted in production.

## Implementation Progress

The following foundation work has been completed:

- Added a provider-neutral LLM gateway under `backend/llm/`.
- Added local Ollama and explicit Gemini adapters.
- Added local-only provider policy enforcement.
- Migrated triage prompt helpers away from direct Gemini calls.
- Added structured LLM response validation.
- Added triage event recording and state projection helpers.
- Added correction tracking for patient, symptom, and workflow changes.
- Added validated patient and symptom action models.
- Added hospital-scoped doctor validation during finalization.
- Added centralized settings in `backend/config.py`.
- Added optional signed session tokens and optional kiosk shared-secret validation.
- Added configurable CORS and focused tests for the above behavior.
- Added explicit `HOSPITAL_ID` installation configuration for single-hospital deployments.
- Default sessions now use the configured installation hospital identity.
- Scoped patient lookup, patient creation/update, doctor availability, schedules, and ICD routing by hospital.
- Added PostgreSQL advisory-lock-based queue token allocation with row locking.

OPD slip printing workflow implemented:

- The doctor dashboard edits the slip fields (`PATCH /api/v1/doctor/visits/{id}/slip`), completes the visit (`POST /api/v1/doctor/visits/{id}/complete`), and then uses the **Print slip** button on the completed visit page. The button opens the browser print dialog with a print stylesheet that renders only the OPD slip (A5 page, clinic header, patient details, diagnosis, follow-ups, prescription) so the doctor can hand the printed slip to the patient.
- Printing requires no delivery service, worker process, public base URL, messaging provider, PDF renderer, or new database tables. Completed slips stay read-only in the existing `visits` fields; clinic details come from `CLINIC_NAME`, `CLINIC_ADDRESS`, and `CLINIC_PHONE`.
- Removed the earlier OPD document-link/delivery implementation (documents modules, channel adapters, worker, migration 0005, public/document/kiosk-binding/webhook routes, and patient link pages). Legacy `GET|POST /api/v1/slip/{slip_id}` returns `410 Gone`, and the kiosk token screen shows only the token number.
- Verified with an added dashboard HTTP test covering save → complete → load slip for printing, read-only enforcement after completion, and removal of public document routes. Full suite: 97 tests (93 pass, 4 real-service skipped). Frontend `npm run lint` exits 0 with one pre-existing `AuthContext` fast-refresh warning; `npm run build` passes.

Staff dashboard UI redesigned:

- The `/dr` screens now use a staff workstation layout: branded sign-in, role-aware queue copy, scrollable pages, and a visit chart with live slip preview.
- Doctors and hospital admins can still save slip fields, complete visits, and print. Receptionists and security auditors see the same records without edit or complete controls.
- Logout calls `POST /api/v1/auth/logout` before clearing local tokens.

Kiosk UI redesigned and staff queue made live:

- The patient kiosk now greets with the mascot, shows spoken lines as a speech bubble, presents doctor cards with specialty and availability, reviews the booking before confirmation, and displays the issued token with doctor and department.
- After a token is issued or a visit is completed, the backend publishes a small queue event. Staff dashboards subscribe on `WS /api/v1/doctor/ws/queue` after sending the access token as the first message, then refresh `GET /api/v1/doctor/tokens`. Redis pub/sub fans events across workers; if Redis is unavailable, the same worker still delivers events in-process. The queue page keeps a slower poll as a reconnect safety net.

Additional Phase 0–2/5 work completed:

- Fixed triage prompt helpers to call the gateway (`_call_llm`) instead of an undefined legacy Gemini helper, and let provider failures reach deterministic fallback.
- Blocked external embeddings in local-only mode and added deterministic default-department routing fallback.
- Added fail-closed startup configuration validation, disabled SQL echo by default, and removed legacy `hospital_id or 1` fallbacks in triage code.
- Applied the configured `HOSPITAL_ID` as the SQLAlchemy model default and validated WebSocket hospital installations.
- Added tenant-scoped indexes, a unique `(hospital_id, phone)` patient constraint, and service-date-scoped queue token uniqueness with advisory locking by hospital and service date.
- Added Phase 0 repository foundation files: `README.md`, `.env.example`, `SECURITY.md`, `CONTRIBUTING.md`, `docs/CONFIGURATION.md`, and `docker-compose.yml`.
- Fixed frontend dashboard imports and made kiosk/hospital/WebSocket endpoints configurable; frontend production build verified.
- Added unit tests for startup config validation, prompt gateway paths, deterministic emergency detection, and embedding local-only policy.

Database migration, retention, and integration work completed:

- Added a versioned, dependency-free database migration runner in `backend/databases/migrate.py` with `upgrade`, `status`, and `stamp` commands plus a `schema_migrations` history table.
- Added immutable baseline migration `0001_baseline.py` and hardening migration `0002_tenant_and_queue_hardening.py` covering tenant indexes, unique `(hospital_id, phone)` patients, `queue.service_date`, unique `(hospital_id, service_date, token_number)` queue tokens, and backfill for existing rows.
- Replaced development `Base.metadata.create_all` initialization with the migration runner; legacy development databases can be stamped at revision `0001` and upgraded.
- Added configurable retention settings (`RETENTION_CONVERSATION_DAYS`, `RETENTION_INTAKE_SUMMARY_DAYS`) and dry-run-by-default cleanup CLI `python -m databases.retention` that purges old conversation rows and redacts completed-visit intake summaries.
- Updated configuration reference, README, and contributing guidance for migrations, legacy stamping, and retention operations.
- Added migration tests (fresh apply, idempotency, tenant/queue uniqueness, legacy stamping), retention tests (dry-run, apply, disabled categories), and full intake-flow integration tests (deterministic onboarding through token issuance with sequential service-day tokens and pre-LLM emergency escalation).
- Verified the backend suite with all 40 tests passing in a dependency-complete Python environment; frontend production build also passes.

Typed events, authorization, audit, and log-redaction work completed:

- Added immutable typed `ConversationEvent` objects with an allowlisted event catalog, deep-copied mapping-proxy payloads, and serialization adapters (`backend/triage/events.py`).
- Added frozen typed state models (`PatientFacts`, `SymptomFacts`, `DoctorOption`, `ConversationState`) and dict/typed projection helpers (`backend/triage/state.py`, `project_conversation_state`); existing orchestration continues through the documented dict adapter.
- Expanded event projection to cover corrections, department recommendations, doctor option presentation/selection, token issuance, emergency escalation, and session abandonment.
- Added migration `0003_roles_and_audit_logs.py` introducing `doctors.role` (default `doctor`) and the `audit_logs` table/indexes, plus corresponding models.
- Added staff roles (`doctor`, `receptionist`, `hospital_admin`, `security_auditor`), role and hospital claims in short-lived JWTs (`JWT_EXPIRY_MINUTES`, default 60; `JWT_SECRET` minimum 32 chars), and `require_roles` dependency enforcement across dashboard routes.
- Scoped visit/token access by role and hospital; auditors/receptionists/admins receive hospital-scoped read access while doctors remain limited to their own visits; slip editing/completion is limited to doctors and hospital admins.
- Added failed-login rate limiting/lockout (`LOGIN_MAX_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`, HTTP 429 with `Retry-After`); the limiter is in-process and documented as requiring a shared Redis-backed store for multi-worker deployments.
- Added audit logging (`backend/dashboard/audit.py`) with PHI-key filtering for login success/failure, profile/password changes, visit reads, slip updates, visit completion, public slip reads, and kiosk token issuance.
- Extended retention cleanup to purge old `audit_logs` via `RETENTION_AUDIT_DAYS`.
- Added startup-installed log redaction (`backend/log_redaction.py`) that filters phone numbers, emails, bearer tokens, secrets, and JSON PHI fields from log messages, arguments, and exception tracebacks.
- Added tests for typed events/state, role/JWT/rate-limit/login/audit behavior, log redaction, and updated migration/retention/integration coverage. All 54 backend tests pass and the frontend production build passes.

Versioned protocol, observability, and session-hardening work completed:

- Versioned public APIs under `/api/v1`: triage HTTP (`start`, `message`, `end`, `session/end`), kiosk WebSocket (`/api/v1/triage/ws/kiosk/{hospital_id}/{kiosk_id}`), dashboard auth/doctor/visit routes, and public slips (since retired to `410 Gone` in favour of dashboard printing). `backend/triage/protocol.py` centralizes `API_VERSION`/`API_PREFIX` and stable event envelopes. Deprecated unversioned `/triage/*` and `/ws/kiosk/*` aliases remain temporarily for rollout.
- Stable versioned response types: HTTP triage responses include `api_version`, `emergency`, and `staff_handoff` flags; WebSocket frames include `assistant_text`, `structured_data` (doctor list), `awaiting_confirmation`, `emergency_escalation` (title/message/actions), `token_issued`, and `error` (including `code` for session expiry/unsupported version). WebSocket input validates JSON, protocol version, message type, empty/oversized messages, and transcription failures.
- Frontend protocol updates (`websocket.js`, `useVoiceSession.js`, `sessionMachine.js`, `Conversation.jsx`, `AssistantShell.jsx`): defaults to the `/api/v1` WebSocket URL; shows current stage and voice status; always-visible text fallback with mic-error guidance; structured doctor cards degrade when specialty/availability fields are absent; prominent emergency/staff-handoff screen with `role="alert"` (no mic/doctor/confirm controls); correction hint; explicit confirmation preserved; patient transcript/doctor/session state exists only in React state and is cleared on reset, disconnect, token issuance, and unexpected socket close.
- Dashboard API client now uses `/api/v1`, stores access + refresh tokens, performs a single shared refresh on 401 and retries once; `AuthContext` stores/clears both tokens.
- Added rotating refresh tokens: migration `0004_refresh_tokens.py` + `refresh_tokens` table; login returns `access_token` + `refresh_token` + `expires_in`; `/api/v1/auth/refresh` rotates tokens and detects reuse of a rotated token (revoking the token family); `/api/v1/auth/logout` revokes a refresh token; password change revokes all refresh tokens. Access tokens carry `typ: access`; refresh tokens are stored only as SHA-256 hashes.
- Failed-login protection is now shared through Redis (`LOGIN_REDIS_LIMIT=true`) with in-process fallback if Redis is unavailable; lockout keys are hashed; multi-worker HTTP lockout behavior covered.
- Added request/correlation ID middleware (`backend/app/observability.py`): accepts/validates or generates `X-Request-ID`/`X-Correlation-ID`, echoes them on every response (including unhandled 500 JSON), emits one structured JSON log line per request with method/route template/status/duration/IDs only (no query strings, bodies, or PHI), and installs log redaction.
- Added `GET /health` (liveness + component details for DB, Redis, LLM host reachability, local voice model availability), `GET /ready` (503 unless DB, Redis, and model provider are ready), and `GET /metrics` (Prometheus text with bounded labels: request counts, duration sums/counts, token issuance, session completion, emergency escalations).
- Added tests for versioned routes/protocol/WebSocket emergency flow, observability middleware/health/readiness/metrics, and HTTP login/refresh rotation/reuse/logout/bruteforce/versioned slips; migration tests updated for `0004`. All 72 backend tests pass in the local dependency venv and the frontend production build passes (`npm run lint` exits 0 with two pre-existing warnings).
- Configuration/docs updated for `REFRESH_TOKEN_EXPIRY_DAYS`, `LOGIN_REDIS_LIMIT`, session-secret length validation, `/api/v1` URLs, observability endpoints, and deprecated aliases.

Typed orchestration, safety validation, and operations work completed:

- Completed the typed conversation migration: `backend/triage/logic.py` now converts stored sessions to frozen `ConversationState`, performs all orchestration with immutable `dataclasses.replace` updates on `ConversationState`/`PatientFacts`/`SymptomFacts`/`DoctorOption`, and only serializes back to the session-store dict envelope at the storage boundary. Department recommendation, doctor option presentation, and doctor selection now emit typed allowlisted events (`department_recommended`, `doctor_options_presented`, `doctor_selected`/`doctor_selection_changed`); legacy pending-field defaults are preserved for existing sessions.
- Removed the deprecated unversioned `/triage/*` and `/ws/kiosk/*` aliases; all clients must use `/api/v1`.
- Enforced WebSocket `Origin` allowlisting against `CORS_ORIGINS` for browser handshakes (missing `Origin` remains allowed for authorized non-browser clients). Fixed signed-session creation so session tokens are bound to the configured hospital ID.
- Added security regression coverage (`backend/tests/test_security_hardening.py`) for prompt-injection isolation and schema filtering, oversized HTTP/WebSocket input, malformed input, signed-session mismatch/replay, disallowed WebSocket origins, cross-tenant visit/patient isolation, and existing brute-force/log-redaction/local-only controls.
- Added a synthetic clinical-safety evaluation fixture (`backend/tests/fixtures/clinical_safety_cases.json`) and evaluator test (`test_clinical_safety_eval.py`) covering normal intake, incomplete/contradictory answers, corrections, accented/STT-error transcripts, emergency red flags, adversarial instructions, diagnosis/medication questions, ambiguous doctor choices, and provider-failure fallback. Thresholds enforce emergency recall 1.0, false-escalation rate 0, unsafe-response rate 0, and bounded latency; evaluation is deterministic.
- Added model pinning/integrity tooling (`backend/app/model_manifest.py`): `WHISPER_MODEL_SIZE`, optional `PIPER_MODEL_SHA256` startup checksum verification (fail-closed), and a model inventory CLI. Added sanitized administrative configuration export (`python -m app.config_export`) with passwords, secret values, and API keys excluded.
- Added checksummed backup/restore tooling (`backend/databases/backup.py`, `python -m databases.backup backup|restore|verify`) for PostgreSQL (`pg_dump --format=custom`/`pg_restore`) and SQLite, with SHA-256 manifests, tamper rejection, and restore integrity checks; added round-trip/tamper/PG-argv tests (`test_backup_restore.py`).
- Added operational documentation (`docs/OPERATIONS.md`): development, single-hospital, multi-kiosk, and HA deployment profiles; health/readiness/metrics operations; backup and restore-test procedure; model upgrade/rollback; config export; incident-response runbook for PHI exposure, escalation spikes/model outage, brute force, and retention requests; network/physical security checklist.
- Added a gated real-service integration suite (`backend/tests/test_real_services_integration.py`, enabled with `RUN_REAL_SERVICE_TESTS=1`) covering PostgreSQL migrations, Redis session storage/TTL, readiness/metrics, full HTTP intake finalization, concurrent service-day token allocation under PostgreSQL advisory locks, and versioned WebSocket emergency flow against real PostgreSQL/Redis/Ollama.

The local verification suite now has 97 tests: 93 passed and 4 real-service tests skipped by default when `RUN_REAL_SERVICE_TESTS` is unset. Frontend production build passes; lint exits 0 with one pre-existing `AuthContext` fast-refresh warning.

The gated real-service suite was then executed against the Docker Compose PostgreSQL 16 (pgvector) and Redis 7 services and all 4 tests passed: migrations on PostgreSQL, Redis-backed session storage/TTL, health/readiness/metrics, full HTTP intake finalization, concurrent service-day token allocation under PostgreSQL advisory locks, and versioned WebSocket emergency flow. The readiness model-host probe used a minimal local `/api/tags` stub because the Ollama image/model pull was not completed in this environment; pulling `llama3.2:3b` and running the same suite against real Ollama remains an optional final smoke check. All product phases (0–11) are implemented; remaining work is browser print smoke testing and committing the uncommitted change set.

## 1. Product Boundary

The kiosk is an intake, routing, and queue-management system. It is not a diagnostic or prescribing system.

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

The system must never allow an LLM to directly diagnose, prescribe, assign arbitrary database values, expose another patient's information, or issue a token without deterministic validation and confirmation.

## 2. Deployment and Identity Model

This project is primarily a **single-hospital, self-hosted deployment**. A hospital should be able to clone the repository, run the backend and local services inside its own network, and operate without a central SaaS account or shared multi-hospital control plane.

The default deployment model is:

```text
One hospital installation
  +-- one PostgreSQL database
  +-- one Redis instance
  +-- one or more registered kiosk devices
  +-- one or more doctor dashboard users
  +-- local model and voice services
```

`hospital_id` is therefore not a subscription identifier. It is an optional internal installation/organization identifier used to prevent accidental mixing if a deployment later contains multiple departments, campuses, or test datasets. A simple installation may use one configured hospital record or one fixed installation UUID.

The application must support both:

1. **Single-installation mode**: one hospital owns the entire deployment; tenant configuration is fixed at startup and is not supplied by patients or kiosk URLs.
2. **Managed multi-site mode**: one backend serves multiple hospital installations; every request is explicitly scoped and authorized.

The first release should optimize for single-installation mode and keep multi-site isolation as a defense-in-depth capability, not as a commercial subscription assumption.

### Why authentication still exists

Patient authentication is not required for the kiosk intake flow. A patient should not need an account, password, or hospital login to use a physical kiosk.

Authentication is still required for different reasons:

- **Doctor dashboard**: prevents anyone on the hospital network from reading patient records.
- **Administrator actions**: protects model configuration, retention settings, users, and exports.
- **Kiosk device identity**: prevents an arbitrary device on the network from impersonating a registered kiosk or submitting unlimited requests.
- **Session integrity**: prevents someone who obtains a session identifier from changing another patient's conversation.
- **Auditability**: records which staff member or device accessed or changed data.

These controls should be lightweight and local. They do not require a central identity provider. A hospital can use local dashboard accounts, an internal identity provider, or disable kiosk shared-secret enforcement in development.

The security model should distinguish:

- **Patient access**: unauthenticated physical interaction, limited to the current kiosk session.
- **Kiosk access**: optional device credential or mTLS in production, not a patient login.
- **Staff access**: required authentication and role-based authorization.
- **Administrator access**: required stronger authentication and audit logging.

`REQUIRE_KIOSK_AUTH=false` may be used for local development. Production deployments should set it to `true` and configure `KIOSK_SHARED_SECRET` or a stronger device identity mechanism.

## 3. Current Repository Map

### Backend

- `backend/app/main.py`: FastAPI application, middleware, and router registration.
- `backend/triage/router.py`: HTTP triage start/message/end endpoints and final visit/token creation.
- `backend/triage/ws_router.py`: kiosk WebSocket flow, voice input/output, doctor selection, and token confirmation.
- `backend/triage/logic.py`: current deterministic orchestration and triage state transitions.
- `backend/triage/agent.py`: LLM/local turn analysis, intent detection, fallback extraction, and doctor-choice resolution.
- `backend/triage/prompts.py`: current Gemini client, prompts, schemas, and impression generation.
- `backend/triage/stages.py`: current stage enum.
- `backend/triage/session.py`: Redis session storage with in-process fallback.
- `backend/triage/schemas.py`: HTTP request and response models.
- `backend/triage/voice.py`: speech-to-text and text-to-speech integration.
- `backend/routing/icd_routing.py`: symptom-to-department routing.
- `backend/patient/patients.py`: patient lookup, creation, and update operations.
- `backend/doctor/doctors.py`: doctor lookup and availability operations.
- `backend/databases/models.py`: SQLAlchemy persistence models.
- `backend/databases/db.py`: database engine and session creation.
- `backend/databases/redis_client.py`: Redis client configuration.
- `backend/dashboard/auth.py`: doctor authentication and JWT handling.
- `backend/dashboard/routes_doctor.py`: doctor dashboard, patient/visit access, slip edits, and visit completion.
- `backend/dashboard/slip.py`, `routes_slip.py`: OPD slip payload builder; retired legacy slip link routes (`410 Gone`).
- `backend/tests/test_agentic_logic.py`: current behavior tests.
- `backend/tests/test_dashboard_http.py`: dashboard auth, slip/complete print flow, and retired legacy slip route tests.

### Frontend

- `frontend/kiosk-react-porj/src/screens/Conversation/`: patient conversation UI.
- `frontend/kiosk-react-porj/src/lib/websocket.js`: browser WebSocket client.
- `frontend/kiosk-react-porj/src/hooks/useVoiceSession.js`: audio session behavior.
- `frontend/kiosk-react-porj/src/state/sessionMachine.js`: frontend screen state.
- `frontend/kiosk-react-porj/src/dashboard/`: staff dashboard screens, API access, role-aware visit actions, and completed-visit slip printing (`VisitPage.jsx`, `doctor.css` print stylesheet). Doctors and hospital admins edit slips; receptionists and security auditors get a read-only hospital view.
- `frontend/kiosk-react-porj/src/screens/TokenDisplay/`: kiosk token screen with number, doctor, and department.
- `frontend/kiosk-react-porj/src/dashboard/queueSocket.js`: authenticated staff queue WebSocket client.

## 4. Target Architecture

```text
React kiosk
    |
    | HTTPS / authenticated WebSocket
    v
FastAPI gateway
    |
    v
Conversation orchestrator
    |
    +-- Deterministic safety and validation
    +-- LLM intent/fact extraction
    +-- Conversation event store
    +-- State projection
    +-- Hospital tools
    |       +-- patient lookup
    |       +-- patient registration
    |       +-- department routing
    |       +-- doctor availability
    |       +-- token allocation
    |       +-- staff escalation
    |
    v
Provider-neutral LLM gateway
    |
    +-- Ollama / local OpenAI-compatible endpoint
    +-- llama.cpp or vLLM endpoint
    +-- OpenAI
    +-- Anthropic Claude
    +-- Google Gemini
    +-- OpenRouter
    +-- Hospital-specific provider
    |
    v
Hospital-owned PostgreSQL, Redis, model files, audio services, and audit logs
```

The provider gateway is replaceable. The orchestrator, state machine, security policy, and hospital tools are not provider-specific.

## 5. Privacy Modes

The application must expose an explicit privacy mode in configuration.

### 4.1 Local-only mode

This is the default and recommended production mode.

- No external LLM requests.
- No external embeddings.
- No external speech or translation services.
- Ollama, llama.cpp, vLLM, or another hospital-hosted endpoint.
- Local `faster-whisper` or equivalent for transcription.
- Local Piper TTS.
- PostgreSQL and Redis on hospital-controlled infrastructure.
- Optional network egress block at the host or container level.

If `local_only=true`, selecting an external provider must fail closed with a configuration error. It must never silently fall back to an internet provider.

### 4.2 External-provider mode

This mode is optional and must be explicitly enabled by the hospital.

- Every provider must be configured by an administrator.
- The UI and documentation must state that patient content may leave the hospital network.
- A provider request policy must decide whether PHI is allowed.
- The hospital is responsible for legal, regulatory, retention, and vendor agreement review.
- Provider, model, request purpose, and policy decision must be audited.

The application must not describe external-provider mode as fully local.

## 6. Phase 0: Repository and Release Foundation

### Goals

Make the repository reproducible, understandable, and safe for contributors.

### Work

1. Add a root `README.md` describing the product boundary, local-only guarantee, development setup, and supported deployment modes.
2. Add `.env.example` with placeholders only.
3. Add `SECURITY.md` with vulnerability reporting instructions.
4. Add `CONTRIBUTING.md` with coding, testing, migration, and synthetic-data rules.
5. Add a license after confirming the project owner's choice.
6. Document supported Python, Node, PostgreSQL, Redis, and model versions.
7. Add a reproducible backend test command and frontend test/build command.
8. Add Docker Compose for local development with PostgreSQL, Redis, and Ollama.
9. Add a configuration reference documenting every environment variable.
10. Ensure examples contain synthetic patients only.

### Files

- Create `README.md`.
- Create `SECURITY.md`.
- Create `CONTRIBUTING.md`.
- Create `.env.example`.
- Create `docker-compose.yml`.
- Update `pyproject.toml`.

### Acceptance criteria

- A new developer can start the stack from documented commands.
- No secret, production URL, patient record, or real audio exists in the repository.
- The default development configuration uses local services.

## 7. Phase 1: Configuration and Tenant Model

### Goals

Remove hard-coded hospital defaults while keeping the default deployment simple for one self-hosted hospital.

### Work

1. Use the centralized settings layer in `backend/config.py`.
2. Replace remaining legacy `hospital_id or 1` fallbacks with the configured installation identity.
3. Configure one installation identity at startup for single-hospital mode.
4. Make kiosk identity explicit in every session when kiosk registration is enabled.
5. Ensure all patient, doctor, visit, queue, and triage queries filter by `hospital_id`.
6. Add foreign keys and indexes for tenant-scoped queries.
7. Add a unique constraint for patient identifiers within a hospital.
8. Add hospital-level provider configuration without storing API keys in the database unless encrypted.
9. Add configuration validation at startup.

The current implementation uses `HOSPITAL_ID` for the single-installation identity. This is an internal deployment value, not a SaaS tenant or subscription identifier. It should be set once per installation and must not be accepted from patient-controlled input.

### Files

- Create `backend/config.py`.
- Update `backend/app/main.py`.
- Update `backend/databases/models.py`.
- Update `backend/databases/db.py`.
- Update `backend/patient/patients.py`.
- Update `backend/doctor/doctors.py`.
- Update `backend/routing/icd_routing.py`.
- Update `backend/triage/router.py`.
- Update `backend/triage/ws_router.py`.

### Acceptance criteria

- A request for hospital A cannot read or modify hospital B data.
- The application fails at startup when required configuration is missing.
- No route relies on an implicit hospital ID.

## 8. Phase 2: Provider-Neutral LLM Gateway

### Goals

Allow hospitals to select Ollama, OpenAI, Claude, Gemini, OpenRouter, or another compatible provider without changing triage logic.

### Package structure

```text
backend/llm/
  __init__.py
  protocol.py
  models.py
  router.py
  policies.py
  errors.py
  providers/
    __init__.py
    ollama.py
    openai_compatible.py
    anthropic.py
    gemini.py
```

### Core interface

```python
class LLMProvider(Protocol):
    name: str

    def structured_complete(
        self,
        *,
        system_prompt: str,
        user_content: str,
        response_schema: dict,
        request: LLMRequest,
    ) -> LLMResponse: ...
```

The interface must support structured JSON output, timeout, token budget, cancellation, provider metadata, and failure classification.

### Request model

Each request should contain:

- `request_id`;
- `hospital_id`;
- `session_id`;
- `purpose`, such as `turn_analysis`, `question_answer`, or `intake_summary`;
- `privacy_mode`;
- `contains_phi`;
- `max_input_chars`;
- `max_output_tokens`;
- `timeout_seconds`;
- `model`;
- `temperature`;
- `allow_external_provider`.

### Routing algorithm

1. Read hospital and application policy.
2. Reject external providers when local-only mode is active.
3. Select providers allowed for the task purpose.
4. Check provider health and model capability.
5. Select the configured model.
6. Apply timeout and token limits.
7. Call exactly one provider for the request.
8. Validate the response against the schema.
9. Return a typed response or a typed failure.
10. Record provider metadata without recording raw PHI in normal logs.

Do not implement silent provider switching for PHI requests. A fallback must be an explicitly configured and policy-approved provider.

### Migration from current code

- Move the Gemini client from `backend/triage/prompts.py` into `backend/llm/providers/gemini.py`.
- Replace `_call_gemini` with a gateway call.
- Keep prompts near their use case, but make provider invocation generic.
- Add an Ollama adapter first because local-only mode depends on it.
- Add an OpenAI-compatible adapter for Ollama, vLLM, OpenAI-compatible hospital endpoints, and OpenRouter where policy permits.
- Add Anthropic and Gemini adapters after the gateway contract is tested.

### Acceptance criteria

- Triage code imports the gateway interface, never a provider SDK.
- Ollama can run the full turn-analysis path without external network access.
- Local-only mode rejects external providers.
- Invalid, truncated, or non-JSON provider output cannot mutate state.

## 9. Phase 3: Conversation State and Event Model

### Goals

Support natural back-and-forth conversation, corrections, and undo behavior without giving the LLM uncontrolled write access.

### State model

Create typed models for:

- `PatientFacts`;
- `SymptomFacts`;
- `DoctorOption`;
- `ConversationState`;
- `TurnAnalysis`;
- `ProposedAction`;
- `ConversationEvent`.

Do not pass an unbounded mutable dictionary through every layer.

### Events

Use immutable events such as:

- `session_started`;
- `patient_fact_proposed`;
- `patient_fact_confirmed`;
- `patient_fact_corrected`;
- `symptom_fact_added`;
- `symptom_fact_corrected`;
- `urgent_indicator_detected`;
- `department_recommended`;
- `doctor_options_presented`;
- `doctor_selected`;
- `doctor_selection_changed`;
- `review_requested`;
- `booking_confirmed`;
- `token_issued`;
- `session_abandoned`.

The current state is a projection of events. Existing `state` dictionaries can be supported temporarily through an adapter, but new code should use typed state.

### Correction flow

When the patient says “my age is wrong” or “change the doctor”:

1. Classify the turn.
2. Extract only the proposed correction.
3. Validate the value using deterministic rules.
4. Ask for confirmation if the value is ambiguous or sensitive.
5. Append a correction event.
6. Recompute the projected state.
7. Re-run only the affected routing step.
8. Preserve prior facts in the audit history.

Never delete conversation history to implement correction.

### Files

- Create `backend/triage/state.py`.
- Create `backend/triage/events.py`.
- Create `backend/triage/projection.py`.
- Create `backend/triage/actions.py`.
- Update `backend/triage/logic.py`.
- Update `backend/triage/agent.py`.
- Update `backend/triage/session.py`.

### Acceptance criteria

- A patient can correct name, age, gender, phone, symptom, duration, severity, and doctor.
- Corrections do not corrupt unrelated fields.
- A correction that changes department recomputes doctor options.
- Event history shows what changed and when.

## 10. Phase 4: Safe Agent Orchestrator

### Goals

Keep the conversation flexible while keeping all clinical and transactional authority deterministic.

### Turn pipeline

```text
receive message
  -> normalize input
  -> emergency rule scan
  -> call LLM extractor if allowed
  -> validate structured output
  -> merge deterministic extraction and LLM extraction
  -> classify intent
  -> authorize proposed action
  -> apply event
  -> project state
  -> calculate next required step
  -> render response
```

### LLM responsibilities

- Extract patient-reported facts.
- Detect correction intent.
- Detect general questions.
- Detect doctor selection intent.
- Detect confirmation intent.
- Produce a short factual summary.

### Deterministic responsibilities

- Emergency escalation.
- Required-field calculation.
- Age, severity, phone, and input validation.
- Patient identity lookup.
- Tenant authorization.
- Doctor availability.
- Token allocation.
- Database writes.
- Final confirmation.

### Confidence handling

- High confidence: apply safe non-transactional fact updates.
- Medium confidence: ask a clarification question.
- Low confidence: use a deterministic follow-up or staff escalation.
- Never infer missing medical facts.
- Never use confidence alone to issue a token or expose a record.

### Emergency handling

Emergency patterns must be checked before normal routing. The response should:

1. Clearly state that the kiosk cannot assess emergencies.
2. Tell the patient to alert nearby hospital staff immediately.
3. Send a staff escalation event.
4. Stop normal automated routing until staff clears the session.

Expand the current keyword list with configurable hospital rules, but keep the rules local and deterministic.

## 11. Phase 5: Persistence, Sessions, and Transactions

### Goals

Make session and queue behavior reliable under multiple workers and concurrent patients.

### Session storage

- Redis is the production session store.
- In-memory fallback is allowed only in explicit development mode.
- Sessions must have a cryptographically random identifier.
- Bind sessions to hospital, kiosk, and connection context.
- Add idle and absolute expiration.
- Do not store raw session content in ordinary logs.
- Consider encrypting sensitive session payloads before Redis storage.

### Database migrations

Add Alembic or another migration system. Do not rely on `Base.metadata.create_all` for production upgrades.

### Queue allocation

Token allocation must be transactionally safe. Use one of:

- a database sequence scoped by hospital and service day;
- a locked counter row;
- a serializable transaction with a unique constraint.

The current “read latest token, add one” approach is race-prone.

The current implementation now uses a PostgreSQL transaction advisory lock keyed by hospital plus `SELECT ... FOR UPDATE`. A production migration should additionally add a uniqueness constraint appropriate to the hospital's token reset period, such as `(hospital_id, service_date, token_number)`.

### Data retention

Make retention configurable for:

- abandoned sessions;
- raw audio;
- transcripts;
- conversation events;
- intake summaries;
- audit records;
- application logs;
- backups.

Deletion must include primary data, replicas, caches, exports, and temporary files where applicable.

## 12. Phase 6: Authentication and Authorization

Authentication is for staff, administrators, devices, and session integrity. It is not a requirement for patients using a physical kiosk.

### Roles

At minimum support:

- kiosk device;
- receptionist/front desk;
- doctor;
- hospital administrator;
- security/audit administrator.

### Controls

- Use short-lived access tokens.
- Add refresh-token rotation or another revocation strategy.
- Add login rate limiting and lockout protection.
- Require secure password hashing.
- Enforce hospital and role scope on every dashboard query.
- Add audit events for patient record reads and changes.
- Avoid exposing patient data in URL paths where possible.
- Do not trust `hospital_id` supplied by an unauthenticated client.
- Use secure, HTTP-only cookies or carefully managed bearer tokens.

Review `backend/dashboard/auth.py` and `backend/dashboard/routes_doctor.py` before adding more dashboard features.

## 13. Phase 7: Security and Privacy Hardening

### Network security

- HTTPS in production.
- Secure WebSocket connections.
- Strict CORS allowlist from configuration.
- Network egress deny-by-default in local-only deployments.
- Internal services authenticated where practical.
- No provider API keys sent to the browser.

### Logging

- Disable SQLAlchemy `echo` in production.
- Use structured logs with request and correlation IDs.
- Redact names, phone numbers, audio, transcripts, tokens, and clinical details.
- Never log prompts or raw provider responses by default.
- Add a separate, access-controlled debug mode for synthetic data only.

### LLM security

Treat all patient text, retrieved content, and model output as untrusted.

- Use fixed system prompts from application code.
- Do not let patient text redefine tools or policy.
- Validate every response against strict schemas.
- Use allowlisted tools with typed arguments.
- Do not expose prompts, secrets, internal configuration, or other sessions.
- Bound input size, output size, context size, and request frequency.
- Test prompt injection and sensitive-information disclosure.
- Do not grant the model unrestricted database or filesystem access.

### Data protection

- Encrypt database disks and backups.
- Encrypt traffic between services.
- Protect secret material using environment injection or a secret manager.
- Rotate secrets.
- Document workstation and kiosk physical-security requirements.
- Provide secure disposal and reset procedures for kiosk devices.

## 14. Phase 8: API and Frontend Contract

### Backend contract

Version public APIs, for example:

```text
/api/v1/triage/start
/api/v1/triage/message
/api/v1/triage/end
/api/v1/triage/ws/...
/api/v1/auth/...
```

Define stable response types for:

- assistant message;
- structured doctor list;
- clarification request;
- emergency escalation;
- staff handoff;
- token issued;
- recoverable error;
- session expired.

### Frontend behavior

The kiosk must:

- show the current stage;
- show when it is listening or processing;
- allow text fallback when voice fails;
- show structured doctor choices;
- make correction easy;
- require explicit final confirmation;
- display emergency staff instructions prominently;
- clear all patient data when a session ends;
- avoid retaining transcripts in browser storage.

Update `frontend/kiosk-react-porj/src/lib/websocket.js`, `src/hooks/useVoiceSession.js`, and `src/state/sessionMachine.js` when the protocol is versioned.

## 15. Phase 9: Testing and Validation

### Unit tests

Test:

- provider selection;
- local-only rejection of external providers;
- structured output validation;
- fallback behavior;
- correction events;
- state projection;
- emergency handling;
- tenant filtering;
- phone normalization;
- severity validation;
- doctor selection;
- confirmation requirements.

### Integration tests

Test:

- full HTTP triage flow;
- full WebSocket flow;
- Ollama/local provider flow;
- provider timeout and outage;
- Redis outage behavior;
- PostgreSQL transaction behavior;
- concurrent token allocation;
- doctor dashboard authorization;
- session expiry;
- hospital isolation.

### Security tests

Test:

- prompt injection;
- prompt and secret leakage;
- oversized messages;
- malformed JSON;
- replayed session IDs;
- unauthorized hospital IDs;
- cross-tenant patient access;
- brute-force login;
- WebSocket origin enforcement;
- log redaction;
- external-network calls in local-only mode.

### Clinical-safety evaluation

Create a synthetic evaluation set containing:

- normal intake conversations;
- incomplete answers;
- contradictory answers;
- corrections;
- multilingual or accented speech transcripts;
- speech recognition errors;
- emergency symptoms;
- adversarial instructions;
- questions requesting diagnosis or medication;
- ambiguous doctor choices.

Measure extraction accuracy, unsafe-response rate, emergency recall, correction success, false escalation rate, latency, and provider failure recovery.

## 16. Phase 10: Deployment and Operations

### Deployment profiles

Provide documented profiles for:

1. Development: Docker Compose, local PostgreSQL, Redis, and Ollama.
2. Single-hospital production: one private network and local model host.
3. Multi-kiosk hospital: shared backend with registered kiosks.
4. High-availability deployment: replicated API, Redis configuration, PostgreSQL backup/replication, and local model pool.

### Operational requirements

- Health checks for database, Redis, model provider, transcription, and TTS.
- Readiness must fail when required local services are unavailable.
- Metrics for latency, failures, provider usage, session completion, and escalation.
- No PHI in metrics labels.
- Backups with restore tests.
- Incident-response runbook.
- Model version pinning and checksum verification.
- Controlled model upgrades and rollback.
- Administrative configuration export without secrets or patient data.

## 17. Recommended Implementation Order

Implement in this order to minimize rework:

1. Configuration and local development documentation.
2. Tenant-aware access and database migrations.
3. Provider-neutral LLM gateway with Ollama.
4. Typed conversation state and structured turn analysis.
5. Event-based corrections and backtracking.
6. Deterministic emergency and authorization gates.
7. Secure session and transactional queue handling.
8. Dashboard authorization and audit logging.
9. External provider adapters behind explicit policy controls.
10. Frontend protocol updates.
11. Security, integration, and clinical-safety test suites.
12. Deployment, backup, monitoring, and release documentation.

Do not add more autonomous agent capabilities before phases 2 through 7 are complete. The system should first be safe, observable, locally deployable, and provider-independent.

## 18. Definition of Done

The project is ready for an initial open-source release when:

- a hospital can run it without an external service;
- local-only mode is enforced and test-covered;
- provider adapters are replaceable;
- patient and hospital data are tenant-isolated;
- all high-impact actions are deterministic and auditable;
- conversation corrections work without corrupting state;
- emergency indicators trigger staff escalation;
- queue issuance is concurrency-safe;
- dashboard access is authenticated and scoped;
- logs and metrics do not expose PHI by default;
- migrations, backups, retention, and deletion are documented;
- synthetic test data covers normal, failure, and adversarial conversations;
- the repository contains no secrets or real patient data;
- the limitations and clinical scope are clearly documented.

## Phase 11 — OPD slip printing flow (implemented)

OPD slip handover is handled entirely at the hospital: the assigned doctor fills the slip fields from the dashboard, completes the visit, and clicks **Print slip**. The browser print dialog prints only the formatted OPD slip (A5, clinic header, patient details, diagnosis, follow-ups, prescription), which the doctor hands to the patient. Completed slips become read-only; legacy public slip links return `410 Gone`. No delivery service, worker, messaging channel, PDF renderer, public URL, or new migration is required. Configuration is documented in `docs/CONFIGURATION.md`; summary and verification are in the Implementation Progress section and `HANDOFF.md`.
