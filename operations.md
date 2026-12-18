# Operations

## Database migrations

For a new PostgreSQL database with pgvector available, run `poetry run alembic upgrade head` before starting API workers. If the migration account cannot install the vector extension, have the database operator install it first.

For a database initialized with the original `create_all` schema, first back it up and compare its tables, types, indexes, and foreign keys with revision `0001_initial`. If they match, run `poetry run alembic stamp 0001_initial` and then `poetry run alembic upgrade head`. Rehearse the upgrade against a synthetic or properly protected staging copy. Resolve existing duplicate phone identifiers within a hospital and references whose hospital IDs disagree before applying the constraints. The migration fails on conflicts without choosing which records to change.

New queue tokens are unique per hospital and UTC service date. Historical token values are preserved. A rollback that drops schema columns requires a recovery plan and backup first.

## Single-hospital deployment

Run the kiosk, dashboard, and versioned API behind HTTPS on the hospital's network. Proxy WebSockets and keep database, Redis, and model ports private. Configure the reverse proxy to authenticate the physical device and inject its shared secret through a server-side header. Keep proxy and API access logs free of route parameters and request bodies. Run the API with `--no-access-log` unless a redacted access logger is configured.

Each installation configures its own hospital identity. A single configured credential supports one device identity. Managed multi-site authorization, device registration, and high availability require additional implementation.

Use `/health` for API liveness and `/ready` for database, Redis, and local model readiness. Set `REQUIRE_VOICE=true` to include a voice model file check, and test the voice path before admitting kiosk traffic. Staff monitor the dashboard's pending alerts and clear a kiosk alert once they have assisted the patient.

## Retention and recovery

Schedule `PYTHONPATH=backend poetry run python -m databases.retention` with hospital-approved retention periods. The command prunes configured database records for the installation and preserves staff-authored clinical notes. Redis limits abandoned sessions using idle and absolute expiry. Audio uploads are processed with temporary files that are removed after transcription. Protect the temporary directory and periodically sweep crash remnants.

Apply the hospital's policy separately to logs, audit sinks, replicas, caches, exports, and backups. Use encrypted backups and restrict access to restore operators. Regularly restore PostgreSQL into an isolated environment, verify schema revision and row counts, and verify that the application starts against the restored database. Apply retention again before returning a restored installation to service.

On an incident, suspend kiosk intake if needed, notify the hospital's incident lead, preserve relevant access records, rotate affected credentials, and validate service recovery with a synthetic intake. Stage model files from an approved source, record their checksums, test model changes with synthetic conversations, and retain the last approved version for rollback.

The Anthropic adapter uses the [Messages structured-output format](https://platform.claude.com/docs/en/build-with-claude/structured-outputs). Voice synthesis uses the [Piper Python WAV API](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/API_PYTHON.md). Run provider smoke tests with synthetic text before enabling an external provider for an installation.
