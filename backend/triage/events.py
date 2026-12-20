from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from triage.state import ConversationState

ALLOWED_EVENT_TYPES = frozenset(
    {
        "session_started",
        "patient_message_received",
        "patient_fact_proposed",
        "patient_fact_confirmed",
        "patient_fact_corrected",
        "symptom_fact_added",
        "symptom_fact_corrected",
        "urgent_indicator_detected",
        "staff_escalation_requested",
        "department_recommended",
        "doctor_options_presented",
        "doctor_selected",
        "doctor_selection_changed",
        "review_requested",
        "booking_confirmed",
        "token_issued",
        "session_abandoned",
        "workflow_state_changed",
    }
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ConversationEvent:
    """Immutable conversation event stored in the event history.

    The payload is deep-copied and wrapped in a mapping proxy so callers cannot
    mutate an event after it has been appended.
    """

    type: str
    at: str = field(default_factory=_now_iso)
    data: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.type not in ALLOWED_EVENT_TYPES:
            raise ValueError(f"Unsupported conversation event type: {self.type}")
        object.__setattr__(self, "data", MappingProxyType(deepcopy(dict(self.data))))

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "at": self.at, "data": deepcopy(dict(self.data))}

    @classmethod
    def from_dict(cls, raw: "ConversationEvent | dict[str, Any]") -> "ConversationEvent":
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, dict) or not raw.get("type"):
            raise ValueError("Conversation event must be a mapping with a type")
        return cls(
            type=raw["type"],
            at=raw.get("at") or _now_iso(),
            data=raw.get("data") or {},
        )


def make_event(event_type: str, **data: Any) -> ConversationEvent:
    return ConversationEvent(type=event_type, at=_now_iso(), data=data)


def append_event(state: dict[str, Any], event_type: str, **data: Any) -> dict[str, Any]:
    event = make_event(event_type, **data)
    event_dict = event.to_dict()
    state.setdefault("events", []).append(event_dict)
    return event_dict


def record_state_changes(state: dict[str, Any], before: dict[str, Any], after: dict[str, Any]) -> None:
    for section in ("patient_data", "symptom_data"):
        old_values = before.get(section, {})
        new_values = after.get(section, {})
        for field, new_value in new_values.items():
            if old_values.get(field) == new_value:
                continue
            event_type = "patient_fact_corrected" if section == "patient_data" else "symptom_fact_corrected"
            append_event(
                state,
                event_type,
                section=section,
                field=field,
                previous=old_values.get(field),
                value=new_value,
            )

    for field in ("department", "icd_code", "selected_doctor_id", "stage"):
        if before.get(field) != after.get(field):
            append_event(state, "workflow_state_changed", field=field, previous=before.get(field), value=after.get(field))


def project_events(initial_state: dict[str, Any], events: list["ConversationEvent | dict[str, Any]"]) -> dict[str, Any]:
    state = deepcopy(initial_state)
    for raw_event in events:
        event = ConversationEvent.from_dict(raw_event)
        event_type = event.type
        data = event.data

        if event_type in {"patient_fact_corrected", "patient_fact_confirmed"}:
            section = data.get("section", "patient_data")
            field = data.get("field")
            if section == "patient_data" and field:
                state.setdefault("patient_data", {})[field] = data.get("value")
        elif event_type in {"symptom_fact_corrected", "symptom_fact_added"}:
            section = data.get("section", "symptom_data")
            field = data.get("field")
            if section == "symptom_data" and field:
                state.setdefault("symptom_data", {})[field] = data.get("value")
        elif event_type == "workflow_state_changed" and data.get("field"):
            state[data["field"]] = data.get("value")
        elif event_type == "urgent_indicator_detected":
            state["stage"] = "emergency_escalation"
        elif event_type == "department_recommended":
            if "department" in data:
                state["department"] = data.get("department")
            if "icd_code" in data:
                state["icd_code"] = data.get("icd_code")
        elif event_type == "doctor_options_presented":
            state["doctor_options"] = deepcopy(list(data.get("options") or []))
        elif event_type in {"doctor_selected", "doctor_selection_changed"}:
            state["selected_doctor_id"] = data.get("doctor_id")
        elif event_type == "token_issued":
            state["token_number"] = data.get("token_number")
            state["stage"] = "done"
        elif event_type == "session_abandoned":
            state["stage"] = "abandoned"
    return state


def project_conversation_state(
    initial_state: ConversationState, events: list["ConversationEvent | dict[str, Any]"]
) -> ConversationState:
    return ConversationState.from_dict(project_events(initial_state.to_dict(), events))
