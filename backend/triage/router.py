from config import settings

import datetime
import os
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import and_, func, or_, text

from databases.db import get_db
from databases.models import Patients, Queue, Triage, Visits
from llm.policies import external_phi_enabled
from doctor.doctors import get_available_doctors_by_department, get_doctor_by_id
from triage.logic import build_triage_impression, process_message
from triage.actions import ActionValidationError, validate_patient_update
from triage.escalation import alert_staff, get_escalation
from triage.events import append_event
from triage.schemas import (
    TriageEndRequest,
    TriageEndResponse,
    TriageMessageRequest,
    TriageMessageResponse,
    TriageStartResponse,
)
from triage.session import SessionStoreUnavailable, create_session, delete_session, get_session, save_session, serialize_turn
from triage.security import SessionAuthorizationError, create_session_token, verify_kiosk_secret, verify_session_token
from triage.stages import TriageStage

router = APIRouter(prefix="/triage", tags=["triage"])


def _next_queue_token(db: Session, hospital_id: int, service_date: datetime.date) -> int:
    day_start = datetime.datetime.combine(service_date, datetime.time.min)
    next_day = day_start + datetime.timedelta(days=1)
    last_token = db.query(func.max(Queue.token_number)).filter(
        Queue.hospital_id == hospital_id,
        or_(
            Queue.service_date == service_date,
            and_(Queue.service_date.is_(None), Queue.created_at >= day_start, Queue.created_at < next_day),
        ),
    ).scalar()
    return (last_token or 0) + 1


@router.post("/start", response_model=TriageStartResponse)
def start_triage(x_kiosk_secret: str | None = Header(default=None)):
    try:
        verify_kiosk_secret(x_kiosk_secret)
    except SessionAuthorizationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    session_id = create_session(kiosk_id=settings.kiosk_id)
    session_token = None
    if os.getenv("SESSION_SECRET"):
        session_token = create_session_token(session_id, settings.hospital_id, settings.kiosk_id)
    return TriageStartResponse(
        session_id=session_id,
        session_token=session_token,
        external_patient_data_enabled=external_phi_enabled(),
        reply="Hi, I'm here to help. What's bothering you today?",
        stage=TriageStage.GREETING.value,
    )


@router.post("/message", response_model=TriageMessageResponse)
def send_message(payload: TriageMessageRequest, db: Session = Depends(get_db)):
    with serialize_turn(payload.session_id):
        state = get_session(payload.session_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Session expired or not found. Call /triage/start again.")
        if os.getenv("SESSION_SECRET"):
            try:
                verify_session_token(payload.session_token or "", payload.session_id, state.get("hospital_id"), state.get("kiosk_id"))
            except SessionAuthorizationError as exc:
                raise HTTPException(status_code=401, detail=str(exc)) from exc

        resume_after_handoff(db, payload.session_id, state)
        state["messages"].append({"role": "patient", "text": payload.message})
        reply, doctor_options = process_message(db, state, payload.message)
        if state["stage"] == TriageStage.STAFF_HANDOFF.value:
            alert_staff(db, payload.session_id, state)
        state["messages"].append({"role": "assistant", "text": reply})
        save_session(payload.session_id, state)

        return TriageMessageResponse(reply=reply, stage=state["stage"], doctor_options=doctor_options)


def resume_after_handoff(db: Session, session_id: str, state: dict) -> None:
    if state["stage"] == TriageStage.STAFF_HANDOFF.value:
        alert = get_escalation(db, session_id, state["hospital_id"])
        if alert is not None and alert.cleared_at is not None:
            state["stage"] = TriageStage.COLLECTING_SYMPTOMS.value
            state["doctor_options"] = []
            state["selected_doctor_id"] = None


def finalize_triage(db: Session, session_id: str, state: dict) -> TriageEndResponse:

    if state["stage"] != TriageStage.READY_TO_FINALIZE.value:
        raise HTTPException(status_code=400, detail="Triage is not finished yet - doctor has not been confirmed.")

    if not state.get("patient_id") and not state.get("patient_registration_pending"):
        raise HTTPException(status_code=400, detail="Patient details are incomplete. Please continue the intake.")

    hospital_id = state.get("hospital_id") or settings.hospital_id
    alert = get_escalation(db, session_id, hospital_id)
    if alert is not None and alert.cleared_at is None:
        raise HTTPException(status_code=409, detail="This session is awaiting staff assistance.")
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": hospital_id})
    existing = (
        db.query(Visits, Queue)
        .join(Queue, and_(Queue.visit_id == Visits.id, Queue.hospital_id == Visits.hospital_id))
        .filter(Visits.hospital_id == hospital_id, Visits.intake_session_id == session_id)
        .first()
    )
    if existing is not None:
        visit, queue = existing
        doctor = get_doctor_by_id(db, visit.doctor_id, hospital_id=hospital_id)
        return TriageEndResponse(
            token_number=queue.token_number, doctor_name=doctor.name,
            department=visit.department, visit_id=visit.id, slip_id=visit.slip_id,
        )

    doctor = get_doctor_by_id(db, state["selected_doctor_id"], hospital_id=hospital_id)
    if doctor is None:
        raise HTTPException(status_code=400, detail="Selected doctor was not found. Please choose again.")
    if doctor.department != state.get("department"):
        raise HTTPException(status_code=400, detail="Selected doctor is not valid for this department.")

    available_doctors = get_available_doctors_by_department(db, doctor.department, hospital_id=hospital_id)
    if all(available.id != doctor.id for available in available_doctors):
        raise HTTPException(status_code=409, detail="Selected doctor is no longer available. Please choose again.")

    if state.get("patient_id"):
        patient = db.query(Patients).filter_by(id=state["patient_id"], hospital_id=hospital_id).first()
        if patient is None:
            raise HTTPException(status_code=400, detail="Patient details are unavailable.")
    else:
        try:
            facts = validate_patient_update(state.get("patient_data"))
        except ActionValidationError as exc:
            raise HTTPException(status_code=400, detail="Patient details are incomplete.") from exc
        if not all((facts.name, facts.age, facts.gender, facts.phone)):
            raise HTTPException(status_code=400, detail="Patient details are incomplete.")
        patient = db.query(Patients).filter_by(hospital_id=hospital_id, phone=facts.phone).first()
        if patient is None:
            patient = Patients(hospital_id=hospital_id, name=facts.name, age=facts.age, gender=facts.gender, phone=facts.phone)
            db.add(patient)
            db.flush()
        elif " ".join((patient.name or "").casefold().split()) != " ".join(facts.name.casefold().split()):
            raise HTTPException(status_code=409, detail="Please ask the front desk to verify your details.")

    symptom_summary = ", ".join(f"{key}: {value}" for key, value in state["symptom_data"].items() if value)
    state["ai_impression"] = build_triage_impression(state["symptom_data"])

    visit = Visits(
        patient_id=patient.id,
        intake_session_id=session_id,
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
    db.flush()

    service_date = datetime.datetime.now(datetime.UTC).date()
    next_token = _next_queue_token(db, hospital_id, service_date)

    db.add(
        Queue(
            visit_id=visit.id,
            token_number=next_token,
            service_date=service_date,
            status="waiting",
            hospital_id=hospital_id,
        )
    )
    append_event(state, "booking_confirmed")
    append_event(state, "token_issued")
    db.add(Triage(
        visit_id=visit.id, hospital_id=hospital_id,
        conversation_json={"messages": state["messages"], "events": state.get("events", [])},
    ))
    db.commit()

    try:
        delete_session(session_id)
    except SessionStoreUnavailable:
        # The persisted visit identifies duplicate requests until the session expires.
        pass

    return TriageEndResponse(
        token_number=next_token,
        doctor_name=doctor.name,
        department=state["department"],
        visit_id=visit.id,
        slip_id=visit.slip_id,
    )


@router.post("/end", response_model=TriageEndResponse)
def end_triage(payload: TriageEndRequest, db: Session = Depends(get_db)):
    with serialize_turn(payload.session_id):
        state = get_session(payload.session_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Session expired or not found.")
        if os.getenv("SESSION_SECRET"):
            try:
                verify_session_token(payload.session_token or "", payload.session_id, state.get("hospital_id"), state.get("kiosk_id"))
            except SessionAuthorizationError as exc:
                raise HTTPException(status_code=401, detail=str(exc)) from exc

        return finalize_triage(db, payload.session_id, state)
