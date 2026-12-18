import json
import os
from copy import deepcopy
from contextlib import contextmanager
from threading import RLock
import time
import uuid

from redis.exceptions import RedisError

from databases.redis_client import redis_client
from config import settings
from triage.events import append_event
from triage.state import ConversationState

SESSION_TTL_SECONDS = int(os.getenv("SESSION_IDLE_SECONDS", "1800"))
SESSION_MAX_AGE_SECONDS = int(os.getenv("SESSION_MAX_AGE_SECONDS", "7200"))
MEMORY_ONLY = os.getenv("SESSION_STORE", "redis") == "memory"
if SESSION_TTL_SECONDS <= 0 or SESSION_MAX_AGE_SECONDS <= 0:
    raise ValueError("Session expiration limits must be positive")

SESSION_KEY_PREFIX = "triage_session:"
_memory_sessions: dict[str, tuple[float, dict]] = {}


_development_turn_lock = RLock()


class SessionBusy(RuntimeError):
    pass


class SessionStoreUnavailable(RuntimeError):
    pass


@contextmanager
def serialize_turn(session_id: str):
    if MEMORY_ONLY:
        with _development_turn_lock:
            yield
        return

    lock = redis_client.lock(f"triage_turn:{session_id}", timeout=180, blocking_timeout=0)
    try:
        acquired = lock.acquire(blocking=False)
    except RedisError as exc:
        raise SessionStoreUnavailable("Session storage is unavailable") from exc
    if not acquired:
        raise SessionBusy("Session already has a turn in progress")
    try:
        yield
    finally:
        try:
            lock.release()
        except RedisError:
            # Lock ownership expires independently if Redis cannot be reached.
            pass


def _get_memory_session(session_id: str):
    entry = _memory_sessions.get(session_id)
    if entry is None:
        return None

    expires_at, state = entry
    if expires_at <= time.monotonic():
        _memory_sessions.pop(session_id, None)
        return None
    return deepcopy(state)


def create_session(hospital_id: int | None = None, kiosk_id: int | None = None) -> str:
    session_id = str(uuid.uuid4())
    state: ConversationState = {
        "stage": "greeting",
        "created_at_epoch": time.time(),
        "messages": [],
        "patient_data": {
            "name": None,
            "age": None,
            "gender": None,
            "phone": None,
            "is_existing": False,
        },
        "symptom_data": {
            "symptom": None,
            "body_part": None,
            "duration": None,
            "severity": None,
            "red_flags": [],
        },
        "patient_id": None,
        "department": None,
        "icd_code": None,
        "ai_impression": None,
        "doctor_options": [],
        "selected_doctor_id": None,
        "events": [],
        "hospital_id": hospital_id if hospital_id is not None else settings.hospital_id,
        "kiosk_id": kiosk_id,
    }
    append_event(state, "session_started")
    save_session(session_id, state)
    return session_id


def get_session(session_id: str) -> ConversationState | None:
    if MEMORY_ONLY:
        return _get_memory_session(session_id)
    try:
        raw = redis_client.get(f"{SESSION_KEY_PREFIX}{session_id}")
    except RedisError as exc:
        raise SessionStoreUnavailable("Session storage is unavailable") from exc
    return json.loads(raw) if raw else None


def save_session(session_id: str, state: ConversationState) -> None:
    now = time.time()
    created_at = state.setdefault("created_at_epoch", now)
    ttl = min(SESSION_TTL_SECONDS, int(created_at + SESSION_MAX_AGE_SECONDS - now))
    if ttl <= 0:
        delete_session(session_id)
        return
    if MEMORY_ONLY:
        monotonic_now = time.monotonic()
        for key, (expires, _) in list(_memory_sessions.items()):
            if expires <= monotonic_now:
                _memory_sessions.pop(key, None)
        _memory_sessions[session_id] = (monotonic_now + ttl, deepcopy(state))
        return
    try:
        redis_client.setex(f"{SESSION_KEY_PREFIX}{session_id}", ttl, json.dumps(state))
    except RedisError as exc:
        raise SessionStoreUnavailable("Session storage is unavailable") from exc


def delete_session(session_id: str) -> None:
    if MEMORY_ONLY:
        _memory_sessions.pop(session_id, None)
        return
    try:
        redis_client.delete(f"{SESSION_KEY_PREFIX}{session_id}")
    except RedisError as exc:
        raise SessionStoreUnavailable("Session storage is unavailable") from exc
