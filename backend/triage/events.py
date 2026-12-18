from copy import deepcopy
from datetime import datetime, timezone
from typing import Any


def append_event(state: dict[str, Any], event_type: str, **data: Any) -> dict[str, Any]:
    event = {
        "type": event_type,
        "at": datetime.now(timezone.utc).isoformat(),
        "data": deepcopy(data),
    }
    state.setdefault("events", []).append(event)
    return event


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


def project_events(initial_state: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, Any]:
    state = deepcopy(initial_state)
    for event in events:
        event_type = event.get("type")
        data = event.get("data") or {}
        if event_type in {"patient_fact_corrected", "symptom_fact_corrected"}:
            section = data.get("section")
            field = data.get("field")
            if section in {"patient_data", "symptom_data"} and field:
                state.setdefault(section, {})[field] = data.get("value")
        elif event_type == "symptom_correction_undone" and data.get("field"):
            state.setdefault("symptom_data", {})[data["field"]] = data.get("value")
        elif event_type == "workflow_state_changed" and data.get("field"):
            state[data["field"]] = data.get("value")
    return state
