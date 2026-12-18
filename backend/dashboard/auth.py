import datetime
import hashlib
import hmac

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from databases.db import get_db
from databases.models import Doctors
from config import settings

JWT_ALGORITHM = "HS256"
JWT_EXPIRY_MINUTES = 30

bearer_scheme = HTTPBearer(auto_error=False)


def _jwt_secret() -> str:
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured")
    return settings.jwt_secret


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def _credential_version(doctor: Doctors) -> str:
    return hmac.new(_jwt_secret().encode(), (doctor.password_hash or "").encode(), hashlib.sha256).hexdigest()


def create_access_token(doctor: Doctors) -> str:
    now = datetime.datetime.now(datetime.UTC)
    payload = {
        "sub": str(doctor.id), "hospital": doctor.hospital_id, "role": "doctor",
        "iat": now, "exp": now + datetime.timedelta(minutes=JWT_EXPIRY_MINUTES),
        "credential": _credential_version(doctor),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


def get_current_doctor(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Doctors:
    unauthorized = HTTPException(
        status_code=401,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(creds.credentials, _jwt_secret(), algorithms=[JWT_ALGORITHM])
        doctor_id = int(payload["sub"])
        if payload["hospital"] != settings.hospital_id or payload["role"] != "doctor":
            raise unauthorized
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized

    doctor = db.query(Doctors).filter(Doctors.id == doctor_id, Doctors.hospital_id == settings.hospital_id).first()
    credential = payload.get("credential")
    if doctor is None or not isinstance(credential, str) or not hmac.compare_digest(credential, _credential_version(doctor)):
        raise unauthorized
    return doctor
