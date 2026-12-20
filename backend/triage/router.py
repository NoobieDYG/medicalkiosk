import os
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text

from config import settings
from dashboard.audit import record_audit_event
from databases.db import get_db
from databases.models import Queue, Triage, Visits
from doctor.doctors import get_doctor_by_id
from triage.logic import build_triage_impression, process_message
from triage.schemas import (
    TriageEndRequest,
    TriageEndResponse,
    TriageMessageRequest,
    TriageMessageResponse,
    TriageStartResponse,
)
from triage.session import create_session, delete_session, get_session, save_session
from triage.security import SessionAuthorizationError, create_session_token, verify_kiosk_secret, verify_session_token
from triage.stages import TriageStage

router = APIRouter(prefix="/triage", tags=["triage"])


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


@router.post("/start", response_model=TriageStartResponse)
def start_triage(x_kiosk_secret: str | None = Header(default=None)):
    try:
        verify_kiosk_secret(x_kiosk_secret)
    except SessionAuthorizationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    session_id = create_session()
    session_token = None
    if os.getenv("SESSION_SECRET"):
        session_token = create_session_token(session_id, None, None)
    return TriageStartResponse(
        session_id=session_id,
        session_token=session_token,
        reply="Hi, I'm here to help. What's bothering you today?",
        stage=TriageStage.GREETING.value,
    )


@router.post("/message", response_model=TriageMessageResponse)
def send_message(payload: TriageMessageRequest, db: Session = Depends(get_db)):
    state = get_session(payload.session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session expired or not found. Call /triage/start again.")
    if os.getenv("SESSION_SECRET"):
        try:
            verify_session_token(payload.session_token or "", payload.session_id, state.get("hospital_id"), state.get("kiosk_id"))
        except SessionAuthorizationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    state["messages"].append({"role": "patient", "text": payload.message})
    reply, doctor_options = process_message(db, state, payload.message)
    state["messages"].append({"role": "assistant", "text": reply})
    save_session(payload.session_id, state)

    return TriageMessageResponse(reply=reply, stage=state["stage"], doctor_options=doctor_options)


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

    visit = Visits(
        patient_id=state["patient_id"],
        doctor_id=doctor.id,
        symptom_summary=symptom_summary,
        department=state["department"],
        icd_code=state.get("icd_code"),
        ai_impression=state.get("ai_impression"),
        status="waiting",
        hospital_id=hospital_id,
        kiosk_id=state.get("kiosk_id"),
        slip_id=secrets.token_urlsafe(16),
    )
    db.add(visit)
    db.commit()
    db.refresh(visit)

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
    db.commit()

    record_audit_event(
        db,
        action="token.issued",
        hospital_id=hospital_id,
        actor_type="kiosk",
        actor_id=state.get("kiosk_id"),
        resource_type="visit",
        resource_id=visit.id,
        details={"doctor_id": doctor.id, "token_number": next_token},
    )
    delete_session(session_id)

    return TriageEndResponse(
        token_number=next_token,
        doctor_name=doctor.name,
        department=state["department"],
        visit_id=visit.id,
        slip_id=visit.slip_id,
    )


@router.post("/end", response_model=TriageEndResponse)
def end_triage(payload: TriageEndRequest, db: Session = Depends(get_db)):
    state = get_session(payload.session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session expired or not found.")
    if os.getenv("SESSION_SECRET"):
        try:
            verify_session_token(payload.session_token or "", payload.session_id, state.get("hospital_id"), state.get("kiosk_id"))
        except SessionAuthorizationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    return finalize_triage(db, payload.session_id, state)
