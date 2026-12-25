from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from app.model_manifest import verify_model_checksums
from app.observability import RequestContextMiddleware, health_report, metrics, readiness_report
from config import settings, validate_settings
from dashboard.routes_doctor import auth_router, doctor_router
from dashboard.routes_slip import slip_router
from dashboard.ws_queue import router as doctor_queue_ws_router
from log_redaction import install_log_redaction
from triage.protocol import API_VERSION
from triage.router import router as triage_router
from triage.ws_router import router as ws_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    install_log_redaction()
    validate_settings()
    verify_model_checksums()
    yield


app = FastAPI(title="Medical Kiosk API", version=API_VERSION, lifespan=lifespan)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Kiosk-Secret", "X-Request-ID", "X-Correlation-ID"],
    expose_headers=["X-Request-ID", "X-Correlation-ID"],
)
app.include_router(triage_router)
app.include_router(ws_router)
app.include_router(slip_router)
app.include_router(auth_router)
app.include_router(doctor_router)
app.include_router(doctor_queue_ws_router)


@app.get("/health", tags=["ops"])
def health_check():
    return health_report()


@app.get("/ready", tags=["ops"])
def readiness_check():
    status_code, body = readiness_report()
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=status_code, content=body)


@app.get("/metrics", response_class=PlainTextResponse, tags=["ops"])
def metrics_endpoint():
    return PlainTextResponse(metrics.render_prometheus(), media_type="text/plain; version=0.0.4; charset=utf-8")
