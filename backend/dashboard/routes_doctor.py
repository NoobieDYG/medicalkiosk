import datetime
import hashlib
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import settings
from databases.db import atomic_transaction, get_db
from databases.models import Doctors, Patients, Queue, RefreshToken, Visits
from triage.protocol import API_PREFIX
from .audit import record_audit_event
from .queue_bus import publish_queue_event
from .auth import (
    ROLE_DOCTOR,
    ROLE_HOSPITAL_ADMIN,
    ROLE_RECEPTIONIST,
    ROLE_SECURITY_AUDITOR,
    create_access_token,
    get_current_doctor,
    hash_password,
    login_limiter,
    require_roles,
    verify_password,
)
from .slip import build_slip, get_owned_visit

auth_router = APIRouter(prefix=f"{API_PREFIX}/auth", tags=["auth"])
doctor_router = APIRouter(prefix=f"{API_PREFIX}/doctor", tags=["doctor"])


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=72)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=512)


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=512)


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=15)


class PasswordChange(BaseModel):
    old_password: str = Field(max_length=72)
    new_password: str = Field(min_length=8, max_length=72)


class SlipUpdate(BaseModel):
    diagnosis: str | None = Field(default=None, max_length=5000)
    follow_ups: str | None = Field(default=None, max_length=5000)
    prescription: str | None = Field(default=None, max_length=5000)


def doctor_to_dict(doctor: Doctors) -> dict:
    return {
        "id": doctor.id,
        "name": doctor.name,
        "department": doctor.department,
        "phone": doctor.phone,
        "email": doctor.email,
        "role": getattr(doctor, "role", None) or ROLE_DOCTOR,
    }


def _hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _refresh_token_expiry_days() -> int:
    return max(1, int(getattr(settings, "refresh_token_expiry_days", 14)))


def _issue_refresh_token(db: Session, doctor: Doctors) -> tuple[str, RefreshToken]:
    raw_token = secrets.token_urlsafe(48)
    expires_at = datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=_refresh_token_expiry_days())
    row = RefreshToken(
        doctor_id=doctor.id,
        token_hash=_hash_refresh_token(raw_token),
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()
    return raw_token, row


def _revoke_all_refresh_tokens(db: Session, doctor_id: int) -> None:
    now = datetime.datetime.now(datetime.UTC)
    rows = (
        db.query(RefreshToken)
        .filter(RefreshToken.doctor_id == doctor_id, RefreshToken.revoked_at.is_(None))
        .all()
    )
    for row in rows:
        row.revoked_at = now


def _token_pair(doctor: Doctors, refresh_token: str) -> dict:
    return {
        "access_token": create_access_token(
            doctor.id,
            role=getattr(doctor, "role", None) or ROLE_DOCTOR,
            hospital_id=doctor.hospital_id,
        ),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.jwt_expiry_minutes * 60,
        "doctor": doctor_to_dict(doctor),
    }


# ---------- auth ----------

@auth_router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    email_key = body.email.strip().lower()
    retry_after = login_limiter.retry_after(email_key)
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    doctor = (
        db.query(Doctors)
        .filter(func.lower(Doctors.email) == email_key)
        .first()
    )
    # Same message for "no such email" and "wrong password" on purpose.
    if (
        doctor is None
        or not doctor.password_hash
        or not verify_password(body.password, doctor.password_hash)
    ):
        login_limiter.record_failure(
            email_key,
            max_attempts=settings.login_max_attempts,
            lockout_seconds=settings.login_lockout_seconds,
        )
        record_audit_event(
            db,
            action="auth.login_failed",
            hospital_id=doctor.hospital_id if doctor is not None else settings.hospital_id,
            actor_type="staff",
            actor_id=doctor.id if doctor is not None else None,
            resource_type="auth",
            details={"result": "invalid_credentials"},
        )
        raise HTTPException(status_code=401, detail="Invalid email or password")

    login_limiter.clear(email_key)
    with atomic_transaction(db):
        raw_refresh, _row = _issue_refresh_token(db, doctor)
        record_audit_event(
            db,
            action="auth.login_succeeded",
            hospital_id=doctor.hospital_id,
            actor_type="staff",
            actor_id=doctor.id,
            resource_type="auth",
            commit=False,
        )
    return _token_pair(doctor, raw_refresh)


@auth_router.post("/refresh")
def refresh(body: RefreshRequest, db: Session = Depends(get_db)):
    token_hash = _hash_refresh_token(body.refresh_token)
    now = datetime.datetime.now(datetime.UTC)
    row = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()

    def _invalid() -> HTTPException:
        return HTTPException(
            status_code=401,
            detail="Refresh token is invalid or expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if row is None:
        raise _invalid()

    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=datetime.UTC)

    if row.revoked_at is not None:
        # A rotated token being presented again indicates possible theft:
        # revoke every active session for the staff member.
        if row.replaced_by_hash:
            reuse_doctor = db.get(Doctors, row.doctor_id)
            with atomic_transaction(db):
                _revoke_all_refresh_tokens(db, row.doctor_id)
                record_audit_event(
                    db,
                    action="auth.refresh_reuse_detected",
                    hospital_id=reuse_doctor.hospital_id if reuse_doctor is not None else settings.hospital_id,
                    actor_type="staff",
                    actor_id=row.doctor_id,
                    resource_type="auth",
                    commit=False,
                )
        raise _invalid()

    if expires_at <= now:
        with atomic_transaction(db):
            row.revoked_at = now
        raise _invalid()

    doctor = db.get(Doctors, row.doctor_id)
    if doctor is None:
        with atomic_transaction(db):
            row.revoked_at = now
        raise _invalid()

    new_raw = secrets.token_urlsafe(48)
    new_hash = _hash_refresh_token(new_raw)
    with atomic_transaction(db):
        row.revoked_at = now
        row.replaced_by_hash = new_hash
        db.add(
            RefreshToken(
                doctor_id=doctor.id,
                token_hash=new_hash,
                expires_at=now + datetime.timedelta(days=_refresh_token_expiry_days()),
            )
        )
        record_audit_event(
            db,
            action="auth.token_refreshed",
            hospital_id=doctor.hospital_id,
            actor_type="staff",
            actor_id=doctor.id,
            resource_type="auth",
            commit=False,
        )
    return _token_pair(doctor, new_raw)


@auth_router.post("/logout")
def logout(body: LogoutRequest | None = None, db: Session = Depends(get_db)):
    raw = body.refresh_token if body is not None else None
    if raw:
        row = db.query(RefreshToken).filter(RefreshToken.token_hash == _hash_refresh_token(raw)).first()
        if row is not None and row.revoked_at is None:
            with atomic_transaction(db):
                row.revoked_at = datetime.datetime.now(datetime.UTC)
    return {"ok": True}


# ---------- profile ----------

@doctor_router.get("/me")
def get_me(doctor: Doctors = Depends(get_current_doctor)):
    return doctor_to_dict(doctor)


@doctor_router.patch("/me")
def update_me(
    body: ProfileUpdate,
    doctor: Doctors = Depends(get_current_doctor),
    db: Session = Depends(get_db),
):
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if not data:
        raise HTTPException(status_code=400, detail="Nothing to update")
    with atomic_transaction(db):
        for field, value in data.items():
            setattr(doctor, field, value.strip())
        record_audit_event(
            db,
            action="staff.profile_updated",
            hospital_id=doctor.hospital_id,
            actor_type="staff",
            actor_id=doctor.id,
            resource_type="doctor",
            resource_id=doctor.id,
            details={"fields": sorted(data.keys())},
            commit=False,
        )
    db.refresh(doctor)
    return doctor_to_dict(doctor)


@doctor_router.post("/me/password")
def change_password(
    body: PasswordChange,
    doctor: Doctors = Depends(get_current_doctor),
    db: Session = Depends(get_db),
):
    if not doctor.password_hash or not verify_password(body.old_password, doctor.password_hash):
        raise HTTPException(status_code=400, detail="Old password is incorrect")
    new_password_hash = hash_password(body.new_password)
    with atomic_transaction(db):
        doctor.password_hash = new_password_hash
        _revoke_all_refresh_tokens(db, doctor.id)
        record_audit_event(
            db,
            action="auth.password_changed",
            hospital_id=doctor.hospital_id,
            actor_type="staff",
            actor_id=doctor.id,
            resource_type="doctor",
            resource_id=doctor.id,
            commit=False,
        )
    return {"ok": True}


# ---------- token lists ----------

@doctor_router.get("/tokens")
def list_tokens(
    scope: Literal["current", "past"] = "current",
    doctor: Doctors = Depends(
        require_roles(ROLE_DOCTOR, ROLE_RECEPTIONIST, ROLE_HOSPITAL_ADMIN, ROLE_SECURITY_AUDITOR)
    ),
    db: Session = Depends(get_db),
):
    role = getattr(doctor, "role", None) or ROLE_DOCTOR
    q = (
        db.query(Queue, Visits, Patients)
        .join(Visits, Queue.visit_id == Visits.id)
        .join(Patients, Visits.patient_id == Patients.id)
        .filter(Visits.hospital_id == doctor.hospital_id)
    )
    if role == ROLE_DOCTOR:
        q = q.filter(Visits.doctor_id == doctor.id)
    if scope == "current":
        q = q.filter(Queue.status != "completed").order_by(Queue.token_number.asc())
    else:
        q = (
            q.filter(Queue.status == "completed")
            .order_by(Visits.completed_at.desc())
            .limit(50)
        )

    return [
        {
            "visit_id": visit.id,
            "token_number": queue.token_number,
            "patient_name": patient.name,
            "age": patient.age,
            "gender": patient.gender,
            "department": visit.department,
            "status": queue.status,
            "created_at": visit.created_at.isoformat() if visit.created_at else None,
            "completed_at": visit.completed_at.isoformat() if visit.completed_at else None,
        }
        for queue, visit, patient in q.all()
    ]


# ---------- visit detail ----------

def visit_detail(db: Session, visit: Visits) -> dict:
    patient = db.get(Patients, visit.patient_id)
    return {
        "visit_id": visit.id,
        "patient": {
            "name": patient.name,
            "age": patient.age,
            "gender": patient.gender,
            "phone": patient.phone,
        },
        "department": visit.department,
        "symptom_summary": visit.symptom_summary,
        "ai_impression": visit.ai_impression,
        "icd_code": visit.icd_code,
        "slip": build_slip(db, visit),
    }


@doctor_router.get("/visits/{visit_id}")
def get_visit(
    visit_id: int,
    doctor: Doctors = Depends(
        require_roles(ROLE_DOCTOR, ROLE_RECEPTIONIST, ROLE_HOSPITAL_ADMIN, ROLE_SECURITY_AUDITOR)
    ),
    db: Session = Depends(get_db),
):
    visit = get_owned_visit(db, visit_id, doctor)
    record_audit_event(
        db,
        action="visit.viewed",
        hospital_id=doctor.hospital_id,
        actor_type="staff",
        actor_id=doctor.id,
        resource_type="visit",
        resource_id=visit.id,
        details={"role": getattr(doctor, "role", None) or ROLE_DOCTOR},
    )
    return visit_detail(db, visit)


# ---------- saving slip sections / completing ----------

@doctor_router.patch("/visits/{visit_id}/slip")
def save_slip_section(
    visit_id: int,
    body: SlipUpdate,
    doctor: Doctors = Depends(require_roles(ROLE_DOCTOR, ROLE_HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
):
    visit = get_owned_visit(db, visit_id, doctor, for_update=True)
    if visit.completed_at is not None:
        raise HTTPException(status_code=409, detail="Visit is completed and can no longer be edited")

    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if not data:
        raise HTTPException(status_code=400, detail="Nothing to save")

    with atomic_transaction(db):
        for field, value in data.items():
            setattr(visit, field, value.strip())
        record_audit_event(
            db,
            action="visit.slip_updated",
            hospital_id=doctor.hospital_id,
            actor_type="staff",
            actor_id=doctor.id,
            resource_type="visit",
            resource_id=visit.id,
            details={"fields": sorted(data.keys())},
            commit=False,
        )
    db.refresh(visit)
    return build_slip(db, visit)


@doctor_router.post("/visits/{visit_id}/complete")
def complete_visit(
    visit_id: int,
    doctor: Doctors = Depends(require_roles(ROLE_DOCTOR, ROLE_HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
):
    visit = get_owned_visit(db, visit_id, doctor, for_update=True)
    if visit.completed_at is None:
        with atomic_transaction(db):
            visit.completed_at = datetime.datetime.now(datetime.UTC)
            visit.status = "completed"
            queue = db.query(Queue).filter(Queue.visit_id == visit.id).first()
            if queue is not None:
                queue.status = "completed"
            record_audit_event(
                db,
                action="visit.completed",
                hospital_id=doctor.hospital_id,
                actor_type="staff",
                actor_id=doctor.id,
                resource_type="visit",
                resource_id=visit.id,
                commit=False,
            )
        db.refresh(visit)
        queue = db.query(Queue).filter(Queue.visit_id == visit.id).first()
        publish_queue_event(
            {
                "type": "visit.completed",
                "hospital_id": visit.hospital_id,
                "doctor_id": visit.doctor_id,
                "visit_id": visit.id,
                "token_number": queue.token_number if queue is not None else None,
            }
        )
    return visit_detail(db, visit)
