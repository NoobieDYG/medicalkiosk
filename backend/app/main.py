from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings, validate_settings
from dashboard.routes_doctor import auth_router, doctor_router
from dashboard.routes_slip import slip_router
from log_redaction import install_log_redaction
from triage.router import router as triage_router
from triage.ws_router import router as ws_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    install_log_redaction()
    validate_settings()
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Kiosk-Secret"],
)
app.include_router(triage_router)
app.include_router(ws_router)
app.include_router(slip_router)
app.include_router(auth_router)
app.include_router(doctor_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
