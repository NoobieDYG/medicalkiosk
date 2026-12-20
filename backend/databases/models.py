from sqlalchemy import *
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
from config import settings
from .db import Base
import datetime


def _default_hospital_id(context=None):
    return settings.hospital_id


class Patients(Base):
    __tablename__ = 'patients'
    __table_args__ = (
        UniqueConstraint("hospital_id", "phone", name="uq_patients_hospital_phone"),
        Index("ix_patients_hospital_id", "hospital_id"),
    )

    id = Column(Integer, primary_key = True, index= True)
    hospital_id= Column(Integer,default=_default_hospital_id,nullable=False)
    name = Column(String, index=True)
    age= Column(Integer)
    gender= Column(String)
    phone= Column(VARCHAR(15))
    created_at= Column(DateTime, default=lambda: datetime.datetime.now(datetime.UTC))


class Doctors(Base):
    __tablename__ = 'doctors'
    __table_args__ = (
        Index("ix_doctors_hospital_department", "hospital_id", "department"),
    )

    id = Column(Integer, primary_key=True, index=True)
    hospital_id = Column(Integer, default=_default_hospital_id, nullable=False)
    name = Column(String, index=True)
    department = Column(String)
    phone = Column(VARCHAR(15))
    available = Column(Boolean, default=True)
    email = Column(String, unique=True)
    password_hash = Column(String)
    role = Column(String, nullable=False, default="doctor")

class DoctorSchedules(Base):
    __tablename__ = 'doctor_schedules'
    __table_args__ = (
        Index("ix_doctor_schedules_hospital_doctor", "hospital_id", "doctor_id"),
    )

    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=_default_hospital_id, nullable=False)
    doctor_id = Column(Integer, ForeignKey('doctors.id'), nullable=False, index=True)
    day_of_week = Column(Integer, nullable=False)  # Monday=0 ... Sunday=6, matches Python's datetime.weekday()
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)


class Visits(Base):
    __tablename__ = 'visits'
    __table_args__ = (
        Index("ix_visits_hospital_doctor", "hospital_id", "doctor_id"),
        Index("ix_visits_hospital_patient", "hospital_id", "patient_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    hospital_id = Column(Integer, default=_default_hospital_id, nullable=False)
    kiosk_id = Column(Integer, default = 1, nullable = True)
    patient_id = Column(Integer, ForeignKey('patients.id'), nullable=False, index=True)
    doctor_id = Column(Integer, ForeignKey('doctors.id'), nullable=False, index=True)
    symptom_summary = Column(String)
    department = Column(String)
    icd_code = Column(String)
    ai_impression = Column(String)
    status = Column(String, default="waiting")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.UTC))
    diagnosis=Column(Text)
    follow_ups=Column(Text)
    prescription=Column(Text)
    slip_id=Column(String, unique=True, index=True)
    completed_at = Column(DateTime) 


class Queue(Base):
    __tablename__ = 'queue'
    __table_args__ = (
        UniqueConstraint(
            "hospital_id",
            "service_date",
            "token_number",
            name="uq_queue_hospital_service_date_token",
        ),
        Index("ix_queue_hospital_service_date_status", "hospital_id", "service_date", "status"),
    )

    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=_default_hospital_id, nullable=False)
    visit_id = Column(Integer, ForeignKey('visits.id'), nullable=False, index=True)
    token_number = Column(Integer)
    status = Column(String, default="waiting", index=True)
    service_date = Column(Date, nullable=False, default=lambda: datetime.datetime.now(datetime.UTC).date())
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.UTC))


class Triage(Base):
    __tablename__ = 'triage'
    __table_args__ = (
        Index("ix_triage_hospital_visit", "hospital_id", "visit_id"),
    )

    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=_default_hospital_id, nullable=False)
    visit_id = Column(Integer, ForeignKey('visits.id'), nullable=False, index=True)
    conversation_json = Column(JSON)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.UTC))


class ICDCodes(Base):
    __tablename__ = 'icd_codes'
    __table_args__ = (
        Index("ix_icd_codes_hospital_code", "hospital_id", "code"),
    )

    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=_default_hospital_id, nullable=False)
    code = Column(String, nullable=False, index=True)
    description = Column(String, nullable=False)
    department = Column(String, nullable=False)
    embedding = Column(Vector(512))  # Adjust the dimension based on your embedding model


class AuditLog(Base):
    __tablename__ = 'audit_logs'
    __table_args__ = (
        Index("ix_audit_logs_hospital_created", "hospital_id", "created_at"),
        Index("ix_audit_logs_actor", "actor_type", "actor_id"),
        Index("ix_audit_logs_action", "action"),
    )

    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, nullable=False)
    actor_type = Column(String, nullable=False)
    actor_id = Column(Integer, nullable=True)
    action = Column(String, nullable=False)
    resource_type = Column(String, nullable=True)
    resource_id = Column(String, nullable=True)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.datetime.now(datetime.UTC))



class RefreshToken(Base):
    __tablename__ = 'refresh_tokens'
    __table_args__ = (
        Index("ix_refresh_tokens_doctor", "doctor_id"),
        Index("ix_refresh_tokens_token_hash", "token_hash"),
    )

    id = Column(Integer, primary_key=True)
    doctor_id = Column(Integer, ForeignKey("doctors.id"), nullable=False)
    token_hash = Column(String, nullable=False, unique=True)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    replaced_by_hash = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.datetime.now(datetime.UTC))
