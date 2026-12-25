import os

from fastapi import HTTPException
from sqlalchemy.orm import Session

from databases.models import Doctors, Patients, Queue, Visits


HOSPITAL_SCOPED_ROLES = frozenset({"hospital_admin", "receptionist", "security_auditor"})


def get_owned_visit(
    db: Session,
    visit_id: int,
    doctor: Doctors,
    *,
    for_update: bool = False,
) -> Visits:
    role = getattr(doctor, "role", None) or "doctor"
    query = db.query(Visits).filter(
        Visits.id == visit_id,
        Visits.hospital_id == doctor.hospital_id,
    )
    if role == "doctor":
        query = query.filter(Visits.doctor_id == doctor.id)
    elif role not in HOSPITAL_SCOPED_ROLES:
        raise HTTPException(status_code=403, detail="Insufficient role permissions")
    if for_update:
        query = query.with_for_update()

    visit = query.first()
    if visit is None:
        raise HTTPException(status_code=404, detail="Visit not found")
    return visit


def build_slip(db: Session, visit: Visits) -> dict:
    patient = db.get(Patients, visit.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    doctor = db.get(Doctors, visit.doctor_id)
    queue = (
        db.query(Queue)
        .filter(Queue.visit_id == visit.id, Queue.hospital_id == visit.hospital_id)
        .first()
    )

    return {
        "clinic": {
            "name": os.getenv("CLINIC_NAME", ""),
            "address": os.getenv("CLINIC_ADDRESS", ""),
            "phone": os.getenv("CLINIC_PHONE", ""),
        },
        "token_number": queue.token_number if queue else None,
        "issued_at": visit.created_at.isoformat() + "Z" if visit.created_at else None,
        "patient": {
            "name": patient.name,
            "age": patient.age,
            "gender": patient.gender,
        },
        "doctor": {
            "name": doctor.name if doctor else "",
            "department": doctor.department if doctor else visit.department,
        },
        "diagnosis": visit.diagnosis,
        "follow_ups": visit.follow_ups,
        "prescription": visit.prescription,
        "status": "completed" if visit.completed_at else "open",
    }
