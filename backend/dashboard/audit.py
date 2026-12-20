"""Audit event helper for staff, kiosk, and public slip access."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from databases.models import AuditLog

FORBIDDEN_DETAIL_KEYS = frozenset(
    {
        "name",
        "patient_name",
        "phone",
        "email",
        "address",
        "symptom",
        "symptoms",
        "symptom_summary",
        "ai_impression",
        "conversation",
        "conversation_json",
        "password",
        "password_hash",
        "token",
        "access_token",
        "session_token",
        "secret",
    }
)


def sanitize_audit_details(details: dict[str, Any] | None) -> dict[str, Any] | None:
    if not details:
        return None
    clean: dict[str, Any] = {}
    for key, value in details.items():
        if str(key).lower() in FORBIDDEN_DETAIL_KEYS:
            continue
        if isinstance(value, dict):
            nested = sanitize_audit_details(value)
            if nested:
                clean[key] = nested
        elif isinstance(value, (list, tuple)):
            clean[key] = [item for item in value if isinstance(item, (int, float, bool)) or (isinstance(item, str) and len(item) <= 64)]
        elif value is None or isinstance(value, (int, float, bool)):
            clean[key] = value
        elif isinstance(value, str):
            clean[key] = value[:256]
    return clean or None


def record_audit_event(
    db: Session,
    *,
    action: str,
    hospital_id: int,
    actor_type: str,
    actor_id: int | None = None,
    resource_type: str | None = None,
    resource_id: str | int | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = True,
) -> AuditLog:
    event = AuditLog(
        hospital_id=hospital_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        details=sanitize_audit_details(details),
    )
    db.add(event)
    if commit:
        db.commit()
    else:
        db.flush()
    return event
