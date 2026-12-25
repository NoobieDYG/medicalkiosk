# Architectural & Security Review Findings

Source: independent hard-reviewer pass (read-only) + diff reviewer, 2026-12-21.
Status: open backlog — fix and check off as completed. Verify line numbers before editing; code moves.

## Verdict

Structurally thoughtful (deterministic emergency latch, LLM gateway, tenant-scoped dashboard, hashed rotating refresh tokens) but **not yet safe to expose beyond a trusted LAN**: auth on the kiosk paths is fail-open by default, free-text LLM output reaches patients unvalidated, and finalization/session storage have multi-worker races that lose or orphan PHI-bearing records.

## Critical

- [ ] **1. Kiosk authentication is effectively optional on both transports**
  - `backend/triage/security.py:52-66` — missing `Origin` skips the origin check; empty `KIOSK_SHARED_SECRET` + `REQUIRE_KIOSK_AUTH=false` (current `.env`) means no kiosk credential at all.
  - `backend/triage/ws_router.py:240-255` — WS path checks only those two; the signed session token (`security.py:20-43`) is never used there.
  - `backend/triage/router.py:49-59` — HTTP `_verify_session` silently no-ops unless `SESSION_SECRET` is set (raw `os.getenv`, bypassing validated `settings`).
  - Impact: anyone who can reach the backend can open triage sessions, drive intake, and issue queue tokens on a hospital LAN.
  - Fix: require kiosk auth fail-closed in production config; bind WS sessions to the HMAC token issued at start; reject missing `Origin` for browser-class clients.

- [ ] **2. Unvalidated LLM free text is spoken to the patient and written to the chart**
  - `backend/triage/agent.py:286-295`, `backend/triage/prompts.py:167-180` — `answer_patient_question` and `generate_ai_impression` return `complete_text` output verbatim; no length cap, diagnosis/prescription filter, or disclaimer enforcement.
  - Patient-controlled text is interpolated into the user prompt (`prompts.py:147-173`); the “end with exactly…” instruction in `IMPRESSION_SYSTEM_PROMPT:14` is unenforced.
  - Impact: the no-diagnosis boundary rests entirely on prompt wording.
  - Fix: validate/clamp all free-text output (length, forbidden clinical directives, mandatory disclaimer); deterministic fallback on violation.

## High

- [ ] **3. Patient PII sent to external LLM by design; local-only can fail open**
  - `backend/triage/agent.py:130-141` — `compact_state_snapshot` includes full `patient_data` (name, phone) + last 6 messages, sent to whichever provider is configured. Current `.env` uses Gemini with key present.
  - `backend/config.py:8-12` — `_bool` returns `False` for any unrecognized value (typo like `LLM_LOCAL_ONLY=treu` disables local-only silently).
  - `backend/llm/policies.py:7-12` re-reads env per request, independent of validated `settings` — config validation and runtime policy can diverge.
  - Fix: unknown booleans = startup error; strip name/phone from LLM snapshots; single-source provider policy through `settings`.

- [ ] **4. Token finalization is non-atomic; SQLite path can mint duplicate tokens / orphan visits**
  - `backend/triage/router.py:142-159` — `Visits` row commits before queue token allocation and queue/triage commits; mid-failure leaves a “waiting” visit with no queue entry.
  - `router.py:32-46` — advisory lock is PostgreSQL-only; on SQLite `with_for_update()` is a no-op, so concurrent finalizations collide on the unique index (`migrations/0002…:61-65`) after the visit already committed.
  - Fix: single transaction for visit+queue+triage+audit; retry-on-unique-violation for token allocation on SQLite.

- [ ] **5. Session store silently bricks multi-worker deployments after a Redis blip**
  - `backend/triage/session.py:64-91` — `_redis_available` is sticky `False` forever after one `RedisError` (until restart); sessions fall to per-process `_memory_sessions` (line 15, unbounded, evicted only on access). Other workers then return `session_expired` (`ws_router.py:134-139`).
  - Fix: per-operation fallback with periodic Redis re-probe, or fail readiness instead of degraded per-worker state.

- [ ] **6. Refresh-token rotation race; access tokens survive logout/password change**
  - `backend/dashboard/routes_doctor.py:217-234` — read-check-revoke with no conditional update/lock: two concurrent refreshes both pass and mint valid successors (defeats reuse detection).
  - `routes_doctor.py:246-254, 290-310` + `auth.py:199-208, 230-238` — logout/password change revoke refresh tokens only; stateless 60-min access JWTs remain valid; no revocation/password-version check.
  - Fix: atomic `UPDATE … WHERE revoked_at IS NULL` claim before issuing successor; add token-version claim tied to password change.

- [ ] **7. Typed `ConversationState` migration is a facade over the dict envelope**
  - `backend/triage/state.py:33-35` docstring calls it a “temporary adapter.” `ConversationState` has no `messages`/`events` fields (`state.py:38-49`); events are appended to the raw dict in parallel (`logic.py:296,309,363,383-384`); `_write_state` (`logic.py:122-129`) merges typed projection back into the dict, keeping legacy `pending_*` keys.
  - `record_state_changes` stores previous+new PHI values in `events` (`events.py:81-100`), but finalization persists only `messages` (`router.py:158`) and deletes the session — the correction audit trail is discarded exactly when it becomes the medical record.
  - Fix: make `messages`/`events` first-class typed fields, persist the event log with the visit, delete the dict adapter.

- [ ] **8. Structured LLM output is type-coerced unsafely**
  - `backend/triage/agent.py:182-188` — `bool(analysis["wants_finalize"])` turns string `"false"` into `True`; Gemini-style schema fed to Ollama (`prompts.py:46-90`, `providers/ollama.py:19-20`) with no server-side validation. Mitigated only because finalization also requires doctor+patient (`logic.py:479`).
  - Fix: strict type checks in `normalize_analysis` (reject non-bool/non-int); validate against schema server-side.

## Medium

- [ ] **9. Public slip URL is a non-expiring PHI capability link** — `backend/dashboard/routes_slip.py:13-27`, `slip.py:57-60`: anyone holding `slip_id` (`secrets.token_urlsafe(16)`, `router.py:140`) gets patient name/age/gender + diagnosis/prescription forever. Fix: short expiry + rotatable links, minimize pre-completion fields.
- [ ] **10. Dashboard credentials in `localStorage` for 14 days** — `frontend/…/doctorApi.js:11-21,43-54`: XSS-exfiltratable refresh token. Fix: httpOnly Secure cookies, or in-memory access + cookie refresh.
- [ ] **11. Tenant-scoping seams are optional-parameter APIs** — `patient/patients.py:6-10,29-33`, `doctor/doctors.py:29-33`, `routing/icd_routing.py:35-37`: omitting `hospital_id=None` returns cross-tenant rows. Also `Doctors.email` globally unique (`models.py:41`) + login by email alone (`routes_doctor.py:136-140`) hard-codes single-tenancy. Fix: make `hospital_id` required everywhere.
- [ ] **12. Login limiter degrades per-worker; account-existence timing oracle** — `dashboard/auth.py:62-94` falls back to in-process counters on any Redis error (N× attempts in multi-worker); `routes_doctor.py:142-146` short-circuits before bcrypt when doctor doesn’t exist.
- [ ] **13. WebSocket input unbounded; sync work blocks event loop** — `ws_router.py:142-144` accepts binary frames of any size (whole to temp file, `voice.py:43-47`); `process_turn`/`transcribe_audio`/`synthesize_speech` are synchronous inside the async handler; no per-connection rate limit; `_llm_retry_after` (`agent.py:260-269`) is process-global.
- [ ] **14. Metrics/health surface** — `/metrics` and `/health` unauthenticated (`app/main.py:43-58`); `health_report` always returns `"ok"` (`observability.py:269-276`) even when DB/Redis down; `_llm_check` makes a live HTTP call per probe; `Metrics.increment` (125-128) accepts unbounded label values.
- [ ] **15. Backup manifests are integrity-only, not authentic** — `databases/backup.py:68-79,112-122`: unsigned SHA-256 beside the dump (anyone who can write the dir can recompute after tampering); SQLite backup is a live-file `copy2` (line 99); PG password via `PGPASSWORD` env (53-54). Fix: HMAC/sign manifests, use `pg_dump` consistent snapshot / SQLite backup API.
- [ ] **16. Voice model checksum opt-in and currently off** — `app/model_manifest.py:53-58` returns silently when `PIPER_MODEL_SHA256` unset (empty in `.env`); ONNX model tracked in git; temp `.webm` files deleted in `finally` (`voice.py:49-51`) but survive a process kill.

## Low

- [ ] **17. `protocol.py:48-50` imports `metrics` from `app.observability` at module bottom** — wire protocol depends on app layer (and `observability` lazily imports `triage.voice:260`, cycle risk). `logic.py:21`/`router.py:15` import metrics through protocol. Fix: move `Metrics` singleton to a leaf module.
- [ ] **18. CORS validation allows `*` with credentials** — `config.py:123-124` only requires non-empty; `app/main.py:28-35` enables `allow_credentials=True`.
- [ ] **19. Migrations diverge quietly** — 0001 baseline omits `doctors.role` (0003) and `queue.service_date` (0002, nullable in model `models.py:99`); `stamp()` (`migrate.py:125-139`) records any revision without verifying predecessors; PG unique constraints vs SQLite unique indexes (0002) differ in names/NULL-phone semantics.
- [ ] **20. Retention is manual-CLI only** — `databases/retention.py` dry-run by default, no scheduler in code; `days=0` means “keep forever” (lines 31,45,67); conversation PHI persists in `Triage.conversation_json` until an operator runs it.

## Also from diff review (not in hard review)

- [ ] **21. Piper fallback branch can silently reintroduce empty audio** — `backend/triage/voice.py:64-67`: `hasattr(voice, "synthesize_wav")` falls back to old `voice.synthesize(text, wav_file)` which produced 44-byte WAVs on piper-tts 1.9.2; `pyproject.toml:23` allows `>=1.6,<2.0`, lock pins 1.6.0. `synthesize_speech` has no non-empty guard; WS router catches exceptions only, so empty WAV is sent as success. Fix: pin/upgrade piper-tts to validated version, assert audio frames present (raise → text-only fallback), add fake-voice unit test for both branches.
- [ ] **22. Gemini default → `flash-lite` lacks quality evidence** — `backend/llm/providers/gemini.py:42`, `.env.example:48`, `docs/CONFIGURATION.md:51`: justified only by 503s; clinical-safety eval mocks the LLM so it cannot detect extraction-quality regression. Fix: run real-Gemini smoke/eval (structured-output adherence, routing accuracy) or keep flash default + document lite as quota fallback.
- [ ] **23. Stale volatile claim in `AGENTS.md:88`** — claimed HEAD `2b059d8`/uncommitted Phase 6–10 set; HEAD is `8401fe3`. Fix: delete tip/status sentence, keep “check `git status`” advice.

## Hypotheses to verify (unconfirmed from code alone)

- [ ] Python 3.14 wheel availability for locked `faster-whisper`/`av==18.0.0`/`ctranslate2`/`piper-tts` (`pyproject.toml:10,22-23`); locked set may never have been installed as-is (local tests ran on 3.12).
- [ ] Concurrent refresh race (#6) and SQLite token collision (#4) exploitability — needs load test.
- [ ] Gemini error strings (`providers/gemini.py:53`) embedding request content into exceptions/logs.
- [ ] CORS `*` + credentials behavior on pinned Starlette (#18); dashboard XSS reachability / CSP posture (`index.html` not inspected; no `dangerouslySetInnerHTML` found).
- [ ] `av` compatibility: lock pins av 18.0.0; temp venv used 16.0.1 after av 19.1.0 broke faster-whisper — neither verified against locked set.
- [ ] Locked piper-tts 1.6.0 exposes `synthesize_wav` (#21); test/lint counts in docs (HANDOFF/AGENTS) vs suite reality — re-run full suite before commit.

## Genuinely sound (keep)

- Emergency detection is deterministic, pre-LLM, and latching (`logic.py:396-399`, `agent.py:144-147`) — though the English substring list is narrow/negation-blind (#13).
- All LLM traffic goes through `llm/router.py` with `validate_request` local-only enforcement (`policies.py:15-21`); embeddings fail closed in local-only mode (`embeddings.py:20-21`).
- Action validation is real: `triage/actions.py` bounds lengths, age, severity, gender, phone digits before state mutation.
- Audit sanitizer drops PHI-detail keys recursively (`dashboard/audit.py:34-51`); request logs carry IDs/metadata only (`observability.py:81-94`); log redaction installed at startup (`main.py:20`).
- Dashboard `get_owned_visit` scopes by hospital + doctor with role checks (`slip.py:12-26`); PG queue allocation uses transaction-scoped advisory lock (`router.py:34-38`).
- Kiosk frontend keeps patient data in React state only, cleared on disconnect/token/emergency (`useVoiceSession.js:75-93,150-180`).
