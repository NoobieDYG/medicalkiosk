from dataclasses import dataclass, field
from typing import Any, TypedDict


@dataclass
class PatientFacts:
    name: str | None = None
    age: int | None = None
    gender: str | None = None
    phone: str | None = None
    is_existing: bool = False


@dataclass
class SymptomFacts:
    symptom: str | None = None
    body_part: str | None = None
    duration: str | None = None
    severity: int | None = None
    red_flags: list[str] = field(default_factory=list)



class DoctorOption(TypedDict):
    id: int
    name: str


class ConversationEvent(TypedDict):
    type: str
    at: str
    data: dict[str, Any]


class ConversationState(TypedDict, total=False):
    stage: str
    messages: list[dict[str, str]]
    events: list[ConversationEvent]
    patient_data: dict[str, Any]
    symptom_data: dict[str, Any]
    doctor_options: list[DoctorOption]
    selected_doctor_id: int | None
    department: str | None
    icd_code: str | None
    patient_id: int | None
    patient_registration_pending: bool
    hospital_id: int
    kiosk_id: int | None
    ai_impression: str | None
    created_at_epoch: float


def state_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "patient_data": dict(state.get("patient_data") or {}),
        "symptom_data": dict(state.get("symptom_data") or {}),
        "department": state.get("department"),
        "icd_code": state.get("icd_code"),
        "selected_doctor_id": state.get("selected_doctor_id"),
        "stage": state.get("stage"),
    }
