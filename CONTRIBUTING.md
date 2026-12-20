# Contributing

## Data and safety rules

- Use synthetic patients, synthetic conversation transcripts, and synthetic audio only.
- Never commit real patient records, real recordings, credentials, production URLs, or provider API keys.
- Keep the kiosk within its product boundary: intake, routing, and queue management. Do not add diagnosis, prescribing, or autonomous clinical decision-making.
- Do not add features that let the LLM bypass deterministic validation, tenant scoping, doctor availability checks, or explicit confirmation.
- Do not allow an implicit fallback from local-only mode to an external provider.

## Coding guidelines

- Keep triage code depending on the gateway in `backend/llm/`, never a provider SDK directly.
- Keep public endpoints under `/api/v1` and add new JSON response fields via `backend/triage/protocol.py` with `api_version`; never log query strings, bodies, prompts, or patient identifiers (use the request/correlation ID middleware in `backend/app/observability.py`).
- Validate all LLM output before applying it to conversation state.
- Scope patient, doctor, visit, queue, and triage queries by `hospital_id`.
- Keep emergency rules and high-impact checks deterministic and local.
- Avoid storing patient data in browser storage, logs, metrics labels, or URL paths.
- Follow the existing module layout and naming conventions.

## Tests

Run the backend unit tests from `backend/`:

```bash
poetry run python -m unittest discover -s tests -p "test_*.py"
```

Run the frontend build and lint from `frontend/kiosk-react-porj/`:

```bash
npm run lint
npm run build
```

Add or update tests for:

- provider policy and structured-output validation;
- correction and event projection behavior;
- emergency escalation;
- tenant scoping;
- phone/severity/age validation;
- doctor selection and confirmation requirements;
- security-sensitive changes.

## Database changes and migrations

- Apply migrations with `cd backend && poetry run python -m databases.migrate upgrade`; inspect with `python -m databases.migrate status`.
- Add new schema changes as numbered migration modules under `backend/databases/migrations/` (`revision`, `down_revision`, `name`, `upgrade(connection)`). Never edit an already-applied migration.
- Migration DDL should work on PostgreSQL (production target) and SQLite (local tests). Use dialect branches where syntax differs.
- For a legacy development database created before migration tracking existed, verify it matches the baseline and run `python -m databases.migrate stamp 0001`, then `upgrade`.
- Include tenant constraints and indexes when adding hospital-scoped tables or queries.
- Never rewrite or delete conversation history to implement a correction; append a correction event instead.
- Retention cleanup (`python -m databases.retention`) is dry-run by default; only run `--apply` through an explicit scheduled operational job.
- Backups (`python -m databases.backup`) must keep checksum manifests; add a restore test when changing schema or backup/restore code.
- Run the clinical-safety evaluation fixture (`python -m unittest tests.test_clinical_safety_eval`) when changing prompts, fallback parsing, or emergency rules.

## Documentation

Update `implementation.md` progress notes and `docs/CONFIGURATION.md` when behavior, configuration, or phase status changes.
