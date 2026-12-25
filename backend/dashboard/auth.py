import datetime
import hashlib
import logging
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
from databases.redis_client import redis_client

try:
    from redis.exceptions import RedisError
except Exception:  # pragma: no cover - redis is a declared dependency
    class RedisError(Exception):  # type: ignore[no-redef]
        pass

logger = logging.getLogger(__name__)

JWT_ALGORITHM = "HS256"

ROLE_DOCTOR = "doctor"
ROLE_RECEPTIONIST = "receptionist"
ROLE_HOSPITAL_ADMIN = "hospital_admin"
ROLE_SECURITY_AUDITOR = "security_auditor"
KNOWN_ROLES = frozenset({ROLE_DOCTOR, ROLE_RECEPTIONIST, ROLE_HOSPITAL_ADMIN, ROLE_SECURITY_AUDITOR})

bearer_scheme = HTTPBearer(auto_error=False)


LOGIN_KEY_PREFIX = "login_lockout:"


class LoginRateLimiter:
    """Failed-login lockout tracker with optional Redis backing.

    When ``client`` is provided, failures and lockouts are stored in Redis so
    every API worker shares the same counters and lockouts. Without a client
    (or when Redis is unavailable), it falls back to a fail-safe in-process
    store so a single-worker deployment and tests keep working.
    """

    def __init__(self, client=None):
        self._client = client
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(key: str) -> str:
        # Lockout keys are opaque hashes of the normalized login identifier.
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return f"{LOGIN_KEY_PREFIX}{digest}"

    def _redis_retry_after(self, key: str) -> int | None:
        if self._client is None:
            return None
        try:
            locked_ttl = int(self._client.ttl(f"{self._key(key)}:locked") or -2)
        except RedisError:
            logger.warning("Redis unavailable during login rate-limit lookup; using in-process limiter")
            return None
        if locked_ttl > 0:
            return locked_ttl
        return 0

    def _redis_record_failure(self, key: str, max_attempts: int, lockout_seconds: int) -> bool | None:
        if self._client is None:
            return None
        redis_key = self._key(key)
        try:
            # Lockout marker is checked first; failure counter uses a fixed
            # observation window matching the lockout duration.
            locked_until = self._client.get(f"{redis_key}:locked")
            if locked_until is not None:
                return True
            failures = int(self._client.incr(redis_key))
            if failures == 1:
                self._client.expire(redis_key, lockout_seconds)
            if failures >= max_attempts:
                self._client.setex(f"{redis_key}:locked", lockout_seconds, "1")
                self._client.delete(redis_key)
                return True
            return False
        except RedisError:
            logger.warning("Redis unavailable during login failure recording; using in-process limiter")
            return None

    def _redis_clear(self, key: str) -> None:
        if self._client is None:
            return
        redis_key = self._key(key)
        try:
            self._client.delete(redis_key, f"{redis_key}:locked")
        except RedisError:
            logger.warning("Redis unavailable during login rate-limit reset; using in-process limiter")

    def retry_after(self, key: str, *, now: float | None = None) -> int:
        redis_ttl = self._redis_retry_after(key)
        if redis_ttl is not None:
            return redis_ttl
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
        max_attempts = settings.login_max_attempts if max_attempts is None else max_attempts
        lockout_seconds = settings.login_lockout_seconds if lockout_seconds is None else lockout_seconds
        redis_locked = self._redis_record_failure(key, max_attempts, lockout_seconds)
        if redis_locked is not None:
            return redis_locked
        now = time.monotonic() if now is None else now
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
        self._redis_clear(key)
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._locked_until.clear()
        if self._client is not None:
            try:
                keys = list(self._client.scan_iter(match=f"{LOGIN_KEY_PREFIX}*"))
                if keys:
                    self._client.delete(*keys)
            except RedisError:
                logger.warning("Redis unavailable during login rate-limit full reset")


def _build_login_limiter() -> LoginRateLimiter:
    try:
        from config import settings as current_settings

        if getattr(current_settings, "redis_url", None) and getattr(current_settings, "login_redis_limit", True):
            return LoginRateLimiter(client=redis_client)
    except Exception:  # pragma: no cover - defensive for import-time settings issues
        pass
    return LoginRateLimiter()


login_limiter = _build_login_limiter()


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
    payload["typ"] = "access"
    if role is not None:
        payload["role"] = role
    if hospital_id is not None:
        payload["hospital_id"] = hospital_id
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


def authenticate_access_token(token: str, db: Session) -> Doctors | None:
    if not token:
        return None
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALGORITHM])
        if payload.get("typ", "access") != "access":
            return None
        doctor_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, RuntimeError):
        return None

    doctor = db.query(Doctors).filter(Doctors.id == doctor_id).first()
    if doctor is None:
        return None
    doctor_role = getattr(doctor, "role", None) or ROLE_DOCTOR
    if "role" in payload and payload.get("role") != doctor_role:
        return None
    if "hospital_id" in payload and payload.get("hospital_id") != doctor.hospital_id:
        return None
    return doctor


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
    doctor = authenticate_access_token(creds.credentials, db)
    if doctor is None:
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
