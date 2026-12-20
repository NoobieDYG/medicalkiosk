"""Request correlation IDs, structured request logging, metrics, and health checks."""

from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import time
import uuid
from collections import defaultdict
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from log_redaction import redact_text

logger = logging.getLogger("app.requests")

REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"
MAX_ID_LENGTH = 128
_SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]+$")

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
correlation_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("correlation_id", default=None)


def _clean_id(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if not value or len(value) > MAX_ID_LENGTH or not _SAFE_ID.match(value):
        return None
    return value


def get_request_id() -> str | None:
    return request_id_var.get()


def get_correlation_id() -> str | None:
    return correlation_id_var.get()


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns/accepts request and correlation IDs and emits one structured log line.

    Response headers expose both IDs so a hospital operator can correlate a
    kiosk symptom report with server logs without logging any PHI.
    """

    async def dispatch(self, request, call_next):
        request_id = _clean_id(request.headers.get(REQUEST_ID_HEADER)) or uuid.uuid4().hex
        correlation_id = _clean_id(request.headers.get(CORRELATION_ID_HEADER)) or request_id
        request_token = request_id_var.set(request_id)
        correlation_token = correlation_id_var.set(correlation_id)
        started = time.perf_counter()
        status_code = 500
        try:
            try:
                response = await call_next(request)
                status_code = response.status_code
            except Exception:
                logger.exception("Unhandled request error")
                response = JSONResponse(
                    status_code=500,
                    content={"detail": "Internal server error", "request_id": request_id},
                )
                status_code = 500
            response.headers[REQUEST_ID_HEADER] = request_id
            response.headers[CORRELATION_ID_HEADER] = correlation_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            route = request.scope.get("route")
            route_path = getattr(route, "path", None) or "/[unmatched]"
            # Log only metadata: method, route template, status, latency, IDs.
            logger.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": request_id,
                        "correlation_id": correlation_id,
                        "method": request.method,
                        "route": route_path,
                        "status": status_code,
                        "duration_ms": duration_ms,
                    },
                    sort_keys=True,
                )
            )
            record_http_request(request.method, route_path, status_code, duration_ms)
            request_id_var.reset(request_token)
            correlation_id_var.reset(correlation_token)


class Metrics:
    """Process-local Prometheus-friendly counters with bounded label cardinality.

    Labels are restricted to low-cardinality route templates and fixed status
    classes/categories; never put patient identifiers or free text in labels.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._durations_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._durations_count: dict[tuple[str, str], int] = defaultdict(int)
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], int] = defaultdict(int)
        self._escalations = 0
        self._tokens_issued = 0
        self._sessions_completed = 0

    def observe_request(self, method: str, route: str, status_code: int, duration_ms: float) -> None:
        status_class = f"{status_code // 100}xx"
        key = (method.upper(), route, status_class)
        with self._lock:
            self._requests[key] += 1
            self._durations_sum[(method.upper(), route)] += duration_ms
            self._durations_count[(method.upper(), route)] += 1

    def increment(self, name: str, value: int = 1, **labels: str) -> None:
        clean_labels = tuple(sorted((str(k), str(v)) for k, v in labels.items()))
        with self._lock:
            self._counters[(name, clean_labels)] += value

    def record_escalation(self) -> None:
        with self._lock:
            self._escalations += 1

    def record_token_issued(self) -> None:
        with self._lock:
            self._tokens_issued += 1

    def record_session_completed(self) -> None:
        with self._lock:
            self._sessions_completed += 1

    def render_prometheus(self) -> str:
        lines: list[str] = []

        def esc(value: str) -> str:
            return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")

        with self._lock:
            lines.append("# HELP kiosk_http_requests_total HTTP requests by method, route template, and status class.")
            lines.append("# TYPE kiosk_http_requests_total counter")
            for (method, route, status_class), count in sorted(self._requests.items()):
                lines.append(
                    f'kiosk_http_requests_total{{method="{esc(method)}",route="{esc(route)}",status_class="{status_class}"}} {count}'
                )
            lines.append("# HELP kiosk_http_request_duration_ms_sum Sum of HTTP request durations in milliseconds.")
            lines.append("# TYPE kiosk_http_request_duration_ms_sum counter")
            for (method, route), total in sorted(self._durations_sum.items()):
                lines.append(
                    f'kiosk_http_request_duration_ms_sum{{method="{esc(method)}",route="{esc(route)}"}} {total:.3f}'
                )
            lines.append("# HELP kiosk_http_request_duration_ms_count Count of timed HTTP requests.")
            lines.append("# TYPE kiosk_http_request_duration_ms_count counter")
            for (method, route), count in sorted(self._durations_count.items()):
                lines.append(
                    f'kiosk_http_request_duration_ms_count{{method="{esc(method)}",route="{esc(route)}"}} {count}'
                )
            lines.append("# HELP kiosk_counters_total Low-cardinality workflow counters.")
            lines.append("# TYPE kiosk_counters_total counter")
            for (name, labels), count in sorted(self._counters.items()):
                label_text = ",".join(f'{key}="{esc(value)}"' for key, value in labels)
                lines.append(f'kiosk_counters_total{{name="{esc(name)}"{"," if label_text else ""}{label_text}}} {count}')
            lines.append("# HELP kiosk_emergency_escalations_total Emergency escalations triggered.")
            lines.append("# TYPE kiosk_emergency_escalations_total counter")
            lines.append(f"kiosk_emergency_escalations_total {self._escalations}")
            lines.append("# HELP kiosk_tokens_issued_total Queue tokens issued.")
            lines.append("# TYPE kiosk_tokens_issued_total counter")
            lines.append(f"kiosk_tokens_issued_total {self._tokens_issued}")
            lines.append("# HELP kiosk_sessions_completed_total Triage sessions completed with a token.")
            lines.append("# TYPE kiosk_sessions_completed_total counter")
            lines.append(f"kiosk_sessions_completed_total {self._sessions_completed}")
        return "\n".join(lines) + "\n"

    def reset(self) -> None:
        with self._lock:
            self._requests.clear()
            self._durations_sum.clear()
            self._durations_count.clear()
            self._counters.clear()
            self._escalations = 0
            self._tokens_issued = 0
            self._sessions_completed = 0


metrics = Metrics()


def record_http_request(method: str, route: str, status_code: int, duration_ms: float) -> None:
    metrics.observe_request(method, route, status_code, duration_ms)


def _db_check() -> dict[str, Any]:
    try:
        from sqlalchemy import text

        from databases.db import engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True}
    except Exception as exc:
        logger.warning("Health check: database unavailable (%s)", type(exc).__name__)
        return {"ok": False, "detail": "database unavailable"}


def _redis_check() -> dict[str, Any]:
    try:
        from databases.redis_client import redis_client

        redis_client.ping()
        return {"ok": True}
    except Exception as exc:
        logger.warning("Health check: redis unavailable (%s)", type(exc).__name__)
        return {"ok": False, "detail": "redis unavailable"}


def _llm_check() -> dict[str, Any]:
    import os

    from llm.policies import local_only, provider_name

    provider = provider_name()
    info: dict[str, Any] = {"ok": True, "provider": provider, "local_only": local_only()}
    if provider == "ollama":
        try:
            import json
            from urllib import request as urlrequest

            base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
            timeout = max(1, int(os.getenv("LLM_TIMEOUT_SECONDS", "10")))
            with urlrequest.urlopen(f"{base_url}/api/tags", timeout=timeout) as response:
                json.loads(response.read().decode("utf-8"))
            info["model_host"] = "reachable"
        except Exception:
            info["ok"] = False
            info["model_host"] = "unreachable"
    elif provider == "gemini":
        info["ok"] = bool(os.getenv("GEMINI_API_KEY")) and not local_only()
    return info


def _voice_check() -> dict[str, Any]:
    info: dict[str, Any] = {}
    try:
        import faster_whisper  # noqa: F401

        info["stt"] = "available"
    except Exception:
        info["stt"] = "unavailable"
    try:
        from triage.voice import PIPER_MODEL_PATH
        import os

        info["tts"] = "available" if os.path.exists(PIPER_MODEL_PATH) else "unavailable"
    except Exception:
        info["tts"] = "unavailable"
    return info


def health_report() -> dict[str, Any]:
    checks = {
        "database": _db_check(),
        "redis": _redis_check(),
        "llm": _llm_check(),
        "voice": _voice_check(),
    }
    return {"status": "ok", "checks": checks}


def readiness_report() -> tuple[int, dict[str, Any]]:
    checks = {
        "database": _db_check(),
        "redis": _redis_check(),
        "llm": _llm_check(),
    }
    required_ok = checks["database"]["ok"] and checks["redis"]["ok"] and checks["llm"]["ok"]
    body = {"status": "ready" if required_ok else "not_ready", "checks": checks}
    return (200 if required_ok else 503), body
