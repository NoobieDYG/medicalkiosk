"""Versioned wire protocol for kiosk HTTP and WebSocket responses.

Every public payload includes ``api_version`` so the kiosk frontend can keep a
stable contract while endpoints evolve. Additive changes stay within v1; a
breaking change requires bumping API_VERSION and the frontend protocol
together.
"""

from __future__ import annotations

from typing import Any

API_VERSION = "v1"
API_PREFIX = "/api/v1"

# WebSocket event types the kiosk frontend understands.
EVENT_ASSISTANT_TEXT = "assistant_text"
EVENT_STRUCTURED_DATA = "structured_data"
EVENT_AWAITING_CONFIRMATION = "awaiting_confirmation"
EVENT_EMERGENCY_ESCALATION = "emergency_escalation"
EVENT_TOKEN_ISSUED = "token_issued"
EVENT_ERROR = "error"

EMERGENCY_TITLE = "Urgent staff assistance needed"


def emergency_payload(stage: str = "emergency_escalation") -> dict[str, Any]:
    return {
        "api_version": API_VERSION,
        "type": EVENT_EMERGENCY_ESCALATION,
        "stage": stage,
        "title": EMERGENCY_TITLE,
        "message": (
            "Some of what you described may need urgent attention. "
            "This kiosk cannot assess emergencies. Please alert the nearest hospital staff member immediately. "
            "A staff member needs to help you before normal kiosk routing can continue."
        ),
        "actions": [{"id": "alert_staff", "label": "Alert the nearest staff member now"}],
    }


def envelope(event_type: str, **fields: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"api_version": API_VERSION, "type": event_type}
    payload.update(fields)
    return payload


# Shared process-local metrics object (re-exported for convenience from the
# observability module to avoid circular imports during app startup).
from app.observability import metrics  # noqa: E402
