import datetime
import math
import threading
import time

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from config import settings
from databases.db import get_db
from databases.models import Doctors

JWT_ALGORITHM = "HS256"

ROLE_DOCTOR = "doctor"
ROLE_RECEPTIONIST = "receptionist"
ROLE_HOSPITAL_ADMIN = "hospital_admin"
ROLE_SECURITY_AUDITOR = "security_auditor"
KNOWN_ROLES = frozenset({ROLE_DOCTOR, ROLE_RECEPTIONIST, ROLE_HOSPITAL_ADMIN, ROLE_SECURITY_AUDITOR})

bearer_scheme = HTTPBearer(auto_error=False)


class LoginRateLimiter:
    """In-process failed-login lockout tracker.

    Good for a single-process deployment and local tests. A multi-worker
    production deployment should back this with Redis or a shared store.
    """

    def __init__(self):
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: str, *, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        with self._lock:
            locked_until = self._locked_until.get(key)
            if locked_until is None:
                return 0
            if locked_until > now:
                return max(1, int(math.ceil(locked_until - now)))
            self._locked_until.pop(key, None)
            self._failures.pop(key, None)
            return 0

    def record_failure(
        self,
        key: str,
        *,
        now: float | None = None,
        max_attempts: int | None = None,
        lockout_seconds: int | None = None,
    ) -> bool:
        now = time.monotonic() if now is None else now
        max_attempts = settings.login_max_attempts if max_attempts is None else max_attempts
        lockout_seconds = settings.login_lockout_seconds if lockout_seconds is None else lockout_seconds
        with self._lock:
            locked_until = self._locked_until.get(key)
            if locked_until is not None and locked_until > now:
                return True
            if locked_until is not None:
                self._locked_until.pop(key, None)
                self._failures.pop(key, None)
            failures = self._failures.get(key, 0) + 1
            if failures >= max_attempts:
                self._locked_until[key] = now + lockout_seconds
                self._failures.pop(key, None)
                return True
            self._failures[key] = failures
            return False

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._locked_until.clear()


login_limiter = LoginRateLimiter()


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


def create_access_token(doctor_id: int, *, role: str | None = None, hospital_id: int | None = None) -> str:
    now = datetime.datetime.now(datetime.UTC)
    expires = now + datetime.timedelta(minutes=settings.jwt_expiry_minutes)
    payload = {"sub": str(doctor_id), "iat": now, "exp": expires}
    if role is not None:
        payload["role"] = role
    if hospital_id is not None:
        payload["hospital_id"] = hospital_id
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
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized

    doctor = db.query(Doctors).filter(Doctors.id == doctor_id).first()
    if doctor is None:
        raise unauthorized
    doctor_role = getattr(doctor, "role", None) or ROLE_DOCTOR
    if "role" in payload and payload.get("role") != doctor_role:
        raise unauthorized
    if "hospital_id" in payload and payload.get("hospital_id") != doctor.hospital_id:
        raise unauthorized
    return doctor


def require_roles(*allowed_roles: str):
    if not allowed_roles or any(role not in KNOWN_ROLES for role in allowed_roles):
        raise ValueError("require_roles needs at least one known role")

    def dependency(doctor: Doctors = Depends(get_current_doctor)) -> Doctors:
        role = getattr(doctor, "role", None) or ROLE_DOCTOR
        if role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient role permissions")
        return doctor

    return dependency
