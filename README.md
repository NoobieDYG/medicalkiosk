# Medical Kiosk

Medical Kiosk is a self-hosted patient intake, department routing, and queue management application. It collects patient-reported information for hospital staff. Diagnosis and prescribing are staff responsibilities. Patients can use a physical kiosk without creating an account.

The default deployment target is a single hospital running PostgreSQL, Redis, Ollama, and voice models on infrastructure it controls. See [the implementation plan](implementation.md) for production and managed multi-site requirements.

## Local development

Use Python 3.14, Poetry 2, Node 22.12 or newer in the Node 22 series, npm, and Docker Compose v2 or later (or compatible later releases). The Compose file specifies PostgreSQL 17 with pgvector, Redis 7.4, and Ollama. Locked application dependencies are in `poetry.lock` and `frontend/kiosk-react-porj/package-lock.json`.

From the repository root, copy `.env.example` to `.env` if you need a new local configuration. Replace the database password placeholder in both entries and generate a local JWT secret using `openssl rand -hex 32`.

```sh
docker compose up -d
docker compose exec ollama ollama pull llama3.2:3b
poetry install
poetry run alembic upgrade head
PYTHONPATH=backend poetry run python -m routing.seed_demo
PYTHONPATH=backend poetry run uvicorn app.main:app --reload --no-access-log
```

In another terminal, run the kiosk UI.

```sh
cd frontend/kiosk-react-porj
npm ci
npm run dev
```

Open `http://localhost:5173`. Vite proxies backend API and WebSocket traffic to `http://127.0.0.1:8000`. The seed command creates a synthetic doctor and schedule. Sign in to the dashboard with `doctor@example.invalid` and the password entered during seeding. Use synthetic patients in development.

The default conversation provider is local Ollama with `llama3.2:3b`. Install models before processing patient data. See the [configuration reference](configuration.md) for voice setup and the controls required for offline operation. See [contribution guidelines](CONTRIBUTING.md) for test commands.

See [Operations](operations.md) for database upgrades, deployment, and retention.
