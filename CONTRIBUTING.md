# Contributing

Use synthetic patients, transcripts, and audio in all fixtures and demos. Use `.env.example` for configuration examples and inject real secrets into the deployment environment.

Run the checks from the repository root.

```sh
DATABASE_URL=sqlite:// PYTHONPATH=backend poetry run python -m unittest discover -s backend/tests
npm --prefix frontend/kiosk-react-porj ci
npm --prefix frontend/kiosk-react-porj run lint
npm --prefix frontend/kiosk-react-porj run build
```

Changes that affect PostgreSQL, Redis, or model services should also be checked against the local Compose services. Review how schema changes affect existing rows and upgrades, and test an upgrade using a synthetic copy of the previous schema. Check both HTTP and WebSocket clients when changing intake behavior.

Run the synthetic fallback evaluation with `PYTHONPATH=backend poetry run python -m tests.evaluate_intake`. Its cases cover recognized phrases, a speech-recognition error, a multilingual emergency, correction, and other intake inputs. Review the misses before clinical acceptance. This small baseline currently misses the speech-recognition and multilingual emergency examples.
