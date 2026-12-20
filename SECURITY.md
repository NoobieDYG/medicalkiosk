# Security Policy

## Reporting a vulnerability

Do not open a public issue for security vulnerabilities or suspected patient-data exposure.

Report findings privately to the project maintainer with:

- a short description of the issue and affected component;
- reproduction steps or a proof of concept using synthetic data only;
- the potential impact, especially whether patient data, tenant isolation, authentication, or token issuance is affected;
- any suggested mitigation.

Do not include real patient information, credentials, or production data in a report. Replace sensitive values with synthetic examples.

## Scope

Security-sensitive areas include:

- local-only LLM and embedding enforcement;
- session token and kiosk authentication;
- hospital/tenant isolation;
- doctor dashboard authentication and authorization;
- emergency escalation behavior;
- queue token allocation and finalization;
- log, audit, and error-message redaction;
- prompt-injection resistance and structured-output validation.

## Deployment expectations

Production deployments should:

- set `LLM_LOCAL_ONLY=true` and only use hospital-hosted model services;
- set `REQUIRE_KIOSK_AUTH=true` and configure `KIOSK_SHARED_SECRET` or stronger device identity;
- configure `JWT_SECRET` and `SESSION_SECRET` with strong random values;
- restrict `CORS_ORIGINS` to known dashboard and kiosk origins;
- terminate TLS for HTTPS and secure WebSocket connections;
- deny outbound network egress except explicitly approved services;
- keep PostgreSQL, Redis, model files, and backups on encrypted hospital-controlled storage;
- avoid enabling `SQL_ECHO` or verbose prompt/response logging;
- pin local speech models with `PIPER_MODEL_SHA256`/`WHISPER_MODEL_SIZE` and keep `docs/OPERATIONS.md` incident-response and backup procedures current.

This repository does not yet provide a complete production-hardening baseline. See `implementation.md` Sections 12–14 for known gaps.
