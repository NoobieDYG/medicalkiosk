import os
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text

from config import settings
from dashboard.audit import record_audit_event
from dashboard.queue_bus import publish_queue_event
from databases.db import get_db
from databases.models import Queue, Triage, Visits
from doctor.doctors import get_doctor_by_id
from triage.logic import build_triage_impression, process_message
from triage.protocol import API_PREFIX, API_VERSION, metrics
from triage.schemas import (
    SessionEndedResponse,
    TriageEndRequest,
    TriageEndResponse,
    TriageMessageRequest,
    TriageMessageResponse,
    TriageStartResponse,
)
from triage.session import create_session, delete_session, get_session, save_session
from triage.security import SessionAuthorizationError, create_session_token, verify_kiosk_secret, verify_session_token
from triage.stages import TriageStage

TRIAGE_PREFIX = f"{API_PREFIX}/triage"
router = APIRouter(prefix=TRIAGE_PREFIX, tags=["triage"])


def _next_queue_token(db: Session, hospital_id: int, service_date) -> int:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        date_key = int(service_date.strftime("%Y%m%d"))
        db.execute(
            text("SELECT pg_advisory_xact_lock(:hospital_key, :date_key)"),
            {"hospital_key": hospital_id, "date_key": date_key},
        )
    last_token = (
        db.query(Queue)
        .filter(Queue.hospital_id == hospital_id, Queue.service_date == service_date)
        .order_by(Queue.token_number.desc())
        .with_for_update()
        .first()
    )
    return (last_token.token_number + 1) if last_token else 1


def _verify_session(payload, state: dict) -> None:
    if os.getenv("SESSION_SECRET"):
        try:
            verify_session_token(
                payload.session_token or "",
                payload.session_id,
                state.get("hospital_id"),
                state.get("kiosk_id"),
            )
        except SessionAuthorizationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc


def start_triage_impl(x_kiosk_secret: str | None = None) -> TriageStartResponse:
    try:
        verify_kiosk_secret(x_kiosk_secret)
    except SessionAuthorizationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    session_id = create_session(hospital_id=settings.hospital_id)
    session_token = None
    if os.getenv("SESSION_SECRET"):
        session_token = create_session_token(session_id, settings.hospital_id, None)
    return TriageStartResponse(
        api_version=API_VERSION,
        session_id=session_id,
        session_token=session_token,
        reply="Hi, I'm here to help. What's bothering you today?",
        stage=TriageStage.GREETING.value,
    )


def send_message_impl(payload: TriageMessageRequest, db: Session) -> TriageMessageResponse:
    state = get_session(payload.session_id)
    if state is None:
        raise HTTPException(
            status_code=404,
            detail=f"Session expired or not found. Call {TRIAGE_PREFIX}/start again.",
        )
    _verify_session(payload, state)

    state["messages"].append({"role": "patient", "text": payload.message})
    reply, doctor_options = process_message(db, state, payload.message)
    state["messages"].append({"role": "assistant", "text": reply})
    save_session(payload.session_id, state)

    stage = state["stage"]
    return TriageMessageResponse(
        api_version=API_VERSION,
        reply=reply,
        stage=stage,
        doctor_options=doctor_options,
        emergency=stage == TriageStage.EMERGENCY_ESCALATION.value,
        staff_handoff=stage == TriageStage.EMERGENCY_ESCALATION.value,
    )


def end_session_impl(payload: TriageEndRequest) -> SessionEndedResponse:
    state = get_session(payload.session_id)
    if state is not None:
        _verify_session(payload, state)
        delete_session(payload.session_id)
    return SessionEndedResponse(api_version=API_VERSION, session_id=payload.session_id, closed=True)


def finalize_triage(db: Session, session_id: str, state: dict) -> TriageEndResponse:
    if state["stage"] != TriageStage.READY_TO_FINALIZE.value:
        raise HTTPException(status_code=400, detail="Triage is not finished yet - doctor has not been confirmed.")

    if not state.get("patient_id"):
        raise HTTPException(status_code=400, detail="Patient details are incomplete. Please continue the intake.")

    hospital_id = state.get("hospital_id") or settings.hospital_id
    doctor = get_doctor_by_id(db, state["selected_doctor_id"], hospital_id=hospital_id)
    if doctor is None:
        raise HTTPException(status_code=400, detail="Selected doctor was not found. Please choose again.")
    if doctor.department != state.get("department"):
        raise HTTPException(status_code=400, detail="Selected doctor is not valid for this department.")

    symptom_summary = ", ".join(f"{key}: {value}" for key, value in state["symptom_data"].items() if value)
    state["ai_impression"] = build_triage_impression(state["symptom_data"])
    doctor_name = doctor.name
    department = state["department"]
    slip_id = secrets.token_urlsafe(16)

    # Visit, queue token, triage transcript, and audit event are one atomic
    # transaction. The advisory lock in _next_queue_token is held until this
    # commit, so token allocation and issuance cannot be split by a failure.
    try:
        visit = Visits(
            patient_id=state["patient_id"],
            doctor_id=doctor.id,
            symptom_summary=symptom_summary,
            department=department,
            icd_code=state.get("icd_code"),
            ai_impression=state.get("ai_impression"),
            status="waiting",
            hospital_id=hospital_id,
            kiosk_id=state.get("kiosk_id"),
            slip_id=slip_id,
        )
        db.add(visit)
        db.flush()

        service_date = datetime.now(timezone.utc).date()
        next_token = _next_queue_token(db, hospital_id, service_date)

        db.add(
            Queue(
                visit_id=visit.id,
                token_number=next_token,
                status="waiting",
                hospital_id=hospital_id,
                service_date=service_date,
            )
        )
        db.add(Triage(visit_id=visit.id, conversation_json=state["messages"], hospital_id=hospital_id))
        record_audit_event(
            db,
            action="token.issued",
            hospital_id=hospital_id,
            actor_type="kiosk",
            actor_id=state.get("kiosk_id"),
            resource_type="visit",
            resource_id=visit.id,
            details={"doctor_id": doctor.id, "token_number": next_token},
            commit=False,
        )
        visit_id = visit.id
        db.commit()
    except Exception:
        db.rollback()
        raise

    metrics.record_token_issued()
    metrics.record_session_completed()
    delete_session(session_id)
    publish_queue_event(
        {
            "type": "token.issued",
            "hospital_id": hospital_id,
            "doctor_id": doctor.id,
            "visit_id": visit_id,
            "token_number": next_token,
        }
    )

    return TriageEndResponse(
        api_version=API_VERSION,
        token_number=next_token,
        doctor_name=doctor_name,
        department=department,
        visit_id=visit_id,
        slip_id=slip_id,
    )


def end_triage_impl(payload: TriageEndRequest, db: Session) -> TriageEndResponse:
    state = get_session(payload.session_id)
    if state is None:
        raise HTTPException(
            status_code=404,
            detail=f"Session expired or not found. Call {TRIAGE_PREFIX}/start again.",
        )
    _verify_session(payload, state)
    return finalize_triage(db, payload.session_id, state)


@router.post("/start", response_model=TriageStartResponse)
def start_triage(x_kiosk_secret: str | None = Header(default=None)):
    return start_triage_impl(x_kiosk_secret)


@router.post("/message", response_model=TriageMessageResponse)
def send_message(payload: TriageMessageRequest, db: Session = Depends(get_db)):
    return send_message_impl(payload, db)


@router.post("/end", response_model=TriageEndResponse)
def end_triage(payload: TriageEndRequest, db: Session = Depends(get_db)):
    return end_triage_impl(payload, db)


@router.post("/session/end", response_model=SessionEndedResponse)
def end_session(payload: TriageEndRequest):
    return end_session_impl(payload)
