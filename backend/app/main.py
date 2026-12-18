import os
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.telemetry import request_telemetry
from config import settings, validate_startup
from dashboard.routes_doctor import auth_router, doctor_router
from dashboard.routes_slip import slip_router
from databases.db import engine
from databases.redis_client import redis_client
from llm.policies import provider_name, validate_provider
from triage.router import router as triage_router
from triage.session import MEMORY_ONLY, SessionBusy, SessionStoreUnavailable
from triage.ws_router import router as ws_router
from triage.voice import PIPER_MODEL_PATH

validate_startup()
validate_provider(provider_name())

app = FastAPI()
app.middleware("http")(request_telemetry)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Kiosk-Secret"],
)
for router in (triage_router, ws_router, slip_router, auth_router, doctor_router):
    app.include_router(router, prefix="/api/v1")
    app.include_router(router, include_in_schema=False)


@app.exception_handler(SessionStoreUnavailable)
def session_storage_unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Session storage is unavailable"})


@app.exception_handler(SessionBusy)
def session_busy(request, exc):
    return JSONResponse(status_code=409, content={"detail": "Session already has a turn in progress"})


@app.get("/health")
def health_check():
    return {"status": "ok"}


def check_local_services() -> None:
    provider = provider_name()
    if provider == "ollama":
        endpoint = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
        model = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
        response = httpx.get(f"{endpoint}/api/tags", timeout=2, trust_env=False)
        response.raise_for_status()
        if model not in {item.get("name") for item in response.json()["models"]}:
            raise RuntimeError("The configured Ollama model is unavailable")
    elif provider == "local_openai_compatible":
        endpoint = os.environ["OPENAI_COMPATIBLE_BASE_URL"].rstrip("/")
        model = os.environ["OPENAI_COMPATIBLE_MODEL"]
        key = os.getenv("OPENAI_COMPATIBLE_API_KEY")
        response = httpx.get(f"{endpoint}/models", timeout=2, trust_env=False,
                             headers={"Authorization": f"Bearer {key}"} if key else {})
        response.raise_for_status()
        if model not in {item.get("id") for item in response.json()["data"]}:
            raise RuntimeError("The configured local model is unavailable")

    if os.getenv("REQUIRE_VOICE", "false").strip().lower() in {"1", "true", "yes", "on"}:
        whisper = os.getenv("WHISPER_MODEL_PATH")
        if not whisper or not (Path(whisper) / "model.bin").is_file():
            raise RuntimeError("The local transcription model is unavailable")
        if not Path(PIPER_MODEL_PATH).is_file() or not Path(f"{PIPER_MODEL_PATH}.json").is_file():
            raise RuntimeError("The local speech synthesis model is unavailable")


@app.get("/ready")
def readiness_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        if not MEMORY_ONLY:
            redis_client.ping()
        check_local_services()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ready"}
