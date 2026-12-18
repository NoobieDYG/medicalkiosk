"""Set up a synthetic doctor and schedule for local development."""

import getpass
import os
from datetime import time

from config import settings
from dashboard.auth import hash_password
from databases.db import SessionLocal
from databases.models import Doctors, DoctorSchedules


def seed():
    if os.getenv("APP_ENV", "development") != "development":
        raise RuntimeError("Demo records are for development")
    password = getpass.getpass("Password for doctor@example.invalid: ")
    if not 8 <= len(password.encode()) <= 72:
        raise ValueError("Choose a password between 8 and 72 bytes")
    with SessionLocal.begin() as db:
        doctor = db.query(Doctors).filter_by(email="doctor@example.invalid").first()
        if doctor is None:
            doctor = Doctors(
                hospital_id=settings.hospital_id, department="General Medicine",
                name="Synthetic Doctor", email="doctor@example.invalid", available=True,
                password_hash=hash_password(password),
            )
            db.add(doctor)
            db.flush()
            db.add_all([
                DoctorSchedules(hospital_id=settings.hospital_id, doctor_id=doctor.id,
                                day_of_week=day, start_time=time.min, end_time=time.max)
                for day in range(7)
            ])
        elif doctor.hospital_id == settings.hospital_id:
            doctor.password_hash = hash_password(password)
        else:
            raise RuntimeError("Demo account belongs to a different hospital")


if __name__ == "__main__":
    seed()
