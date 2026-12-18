from sqlalchemy import *
from pgvector.sqlalchemy import Vector
from .db import Base
import datetime

from config import settings


class Patients(Base):
    __tablename__ = 'patients'
    __table_args__ = (
        UniqueConstraint("hospital_id", "id", name="uq_patients_hospital_id"),
        UniqueConstraint("hospital_id", "phone", name="uq_patients_hospital_phone"),
    )

    id = Column(Integer, primary_key = True, index= True)
    hospital_id= Column(Integer,default=lambda: settings.hospital_id,nullable=False)
    name = Column(String, index=True)
    age= Column(Integer)
    gender= Column(String)
    phone= Column(VARCHAR(15))
    created_at= Column(DateTime, default=lambda: datetime.datetime.now(datetime.UTC))


class Doctors(Base):
    __tablename__ = "doctors"
    __table_args__ = (
        UniqueConstraint("hospital_id", "id", name="uq_doctors_hospital_id"),
        Index("ix_doctors_hospital_department", "hospital_id", "department"),
    )
    id = Column(Integer, primary_key=True, index=True)
    hospital_id = Column(Integer, default=lambda: settings.hospital_id, nullable=False)
    name = Column(String, index=True)
    department = Column(String)
    phone = Column(VARCHAR(15))
    available = Column(Boolean, default=True)
    email = Column(String, unique=True)
    password_hash = Column(String)

class DoctorSchedules(Base):
    __tablename__ = "doctor_schedules"
    __table_args__ = (
        ForeignKeyConstraint(["hospital_id", "doctor_id"], ["doctors.hospital_id", "doctors.id"], name="fk_schedules_hospital_doctor"),
    )
    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=lambda: settings.hospital_id, nullable=False)
    doctor_id = Column(Integer, ForeignKey('doctors.id'), nullable=False, index=True)
    day_of_week = Column(Integer, nullable=False)  # Monday=0 ... Sunday=6, matches Python's datetime.weekday()
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)


class Visits(Base):
    __tablename__ = "visits"
    __table_args__ = (
        UniqueConstraint("hospital_id", "id", name="uq_visits_hospital_id"),
        UniqueConstraint("hospital_id", "intake_session_id", name="uq_visits_hospital_session"),
        ForeignKeyConstraint(["hospital_id", "patient_id"], ["patients.hospital_id", "patients.id"], name="fk_visits_hospital_patient"),
        ForeignKeyConstraint(["hospital_id", "doctor_id"], ["doctors.hospital_id", "doctors.id"], name="fk_visits_hospital_doctor"),
    )
    id = Column(Integer, primary_key=True, index=True)
    hospital_id = Column(Integer, default=lambda: settings.hospital_id, nullable=False)
    intake_session_id = Column(String(36))
    kiosk_id = Column(Integer, nullable=True)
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
    __tablename__ = "queue"
    __table_args__ = (
        ForeignKeyConstraint(["hospital_id", "visit_id"], ["visits.hospital_id", "visits.id"], name="fk_queue_hospital_visit"),
        UniqueConstraint("hospital_id", "service_date", "token_number", name="uq_queue_hospital_day_token"),
    )
    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=lambda: settings.hospital_id, nullable=False)
    visit_id = Column(Integer, ForeignKey('visits.id'), nullable=False, index=True)
    service_date = Column(Date)
    token_number = Column(Integer)
    status = Column(String, default="waiting", index=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.UTC))


class Triage(Base):
    __tablename__ = "triage"
    __table_args__ = (
        ForeignKeyConstraint(["hospital_id", "visit_id"], ["visits.hospital_id", "visits.id"], name="fk_triage_hospital_visit"),
    )
    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=lambda: settings.hospital_id, nullable=False)
    visit_id = Column(Integer, ForeignKey('visits.id'), nullable=False, index=True)
    conversation_json = Column(JSON)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.UTC))


class ICDCodes(Base):
    __tablename__ = "icd_codes"
    __table_args__ = (
        Index("ix_icd_codes_hospital_code", "hospital_id", "code"),
    )
    id = Column(Integer, primary_key=True)
    hospital_id = Column(Integer, default=lambda: settings.hospital_id, nullable=False)
    code = Column(String, nullable=False, index=True)
    description = Column(String, nullable=False)
    department = Column(String, nullable=False)
    embedding = Column(Vector(512))  # Adjust the dimension based on your embedding model



class StaffEscalation(Base):
    __tablename__ = "staff_escalations"

    session_id = Column(String(36), primary_key=True)
    hospital_id = Column(Integer, nullable=False, index=True)
    kiosk_id = Column(Integer)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.datetime.now(datetime.UTC))
    cleared_at = Column(DateTime)
    cleared_by = Column(Integer, ForeignKey("doctors.id"))
