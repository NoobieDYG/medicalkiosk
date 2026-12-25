from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PatientFacts:
    name: str | None = None
    age: int | None = None
    gender: str | None = None
    phone: str | None = None
    is_existing: bool = False


@dataclass(frozen=True)
class SymptomFacts:
    symptom: str | None = None
    body_part: str | None = None
    duration: str | None = None
    severity: int | None = None
    red_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class DoctorOption:
    id: int
    name: str
    specialty: str | None = None
    available: bool | None = None


def doctor_option_from_dict(option: dict[str, Any]) -> DoctorOption:
    available = option.get("available")
    specialty = option.get("specialty") or option.get("department")
    return DoctorOption(
        id=int(option["id"]),
        name=str(option.get("name", "")),
        specialty=str(specialty) if specialty else None,
        available=available if isinstance(available, bool) else None,
    )


def doctor_option_to_dict(option: DoctorOption) -> dict[str, Any]:
    payload: dict[str, Any] = {"id": option.id, "name": option.name}
    if option.specialty:
        payload["specialty"] = option.specialty
    if option.available is not None:
        payload["available"] = option.available
    return payload


@dataclass(frozen=True)
class ConversationState:
    """Typed projection of the conversation state.

    Existing orchestration code still passes dictionaries through a temporary
    adapter via ``from_dict``/``to_dict``; new code should mutate state by
    appending events and projecting into this typed model.
    """

    patient: PatientFacts = field(default_factory=PatientFacts)
    symptoms: SymptomFacts = field(default_factory=SymptomFacts)
    department: str | None = None
    icd_code: str | None = None
    doctor_options: tuple[DoctorOption, ...] = ()
    selected_doctor_id: int | None = None
    stage: str = "greeting"
    patient_id: int | None = None
    hospital_id: int | None = None
    kiosk_id: int | None = None
    ai_impression: str | None = None
    token_number: int | None = None

    @classmethod
    def from_dict(cls, state: dict[str, Any]) -> "ConversationState":
        patient_data = state.get("patient_data") or {}
        symptom_data = state.get("symptom_data") or {}
        options = tuple(
            doctor_option_from_dict(option)
            for option in state.get("doctor_options") or []
            if isinstance(option, dict) and "id" in option
        )
        red_flags = symptom_data.get("red_flags") or ()
        return cls(
            patient=PatientFacts(
                name=patient_data.get("name"),
                age=patient_data.get("age"),
                gender=patient_data.get("gender"),
                phone=patient_data.get("phone"),
                is_existing=bool(patient_data.get("is_existing", False)),
            ),
            symptoms=SymptomFacts(
                symptom=symptom_data.get("symptom"),
                body_part=symptom_data.get("body_part"),
                duration=symptom_data.get("duration"),
                severity=symptom_data.get("severity"),
                red_flags=tuple(red_flags),
            ),
            department=state.get("department"),
            icd_code=state.get("icd_code"),
            doctor_options=options,
            selected_doctor_id=state.get("selected_doctor_id"),
            stage=state.get("stage") or "greeting",
            patient_id=state.get("patient_id"),
            hospital_id=state.get("hospital_id"),
            kiosk_id=state.get("kiosk_id"),
            ai_impression=state.get("ai_impression"),
            token_number=state.get("token_number"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "patient_data": {
                "name": self.patient.name,
                "age": self.patient.age,
                "gender": self.patient.gender,
                "phone": self.patient.phone,
                "is_existing": self.patient.is_existing,
            },
            "symptom_data": {
                "symptom": self.symptoms.symptom,
                "body_part": self.symptoms.body_part,
                "duration": self.symptoms.duration,
                "severity": self.symptoms.severity,
                "red_flags": list(self.symptoms.red_flags),
            },
            "department": self.department,
            "icd_code": self.icd_code,
            "doctor_options": [doctor_option_to_dict(option) for option in self.doctor_options],
            "selected_doctor_id": self.selected_doctor_id,
            "stage": self.stage,
            "patient_id": self.patient_id,
            "hospital_id": self.hospital_id,
            "kiosk_id": self.kiosk_id,
            "ai_impression": self.ai_impression,
            "token_number": self.token_number,
        }


def state_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "patient_data": dict(state.get("patient_data") or {}),
        "symptom_data": dict(state.get("symptom_data") or {}),
        "department": state.get("department"),
        "icd_code": state.get("icd_code"),
        "selected_doctor_id": state.get("selected_doctor_id"),
        "stage": state.get("stage"),
    }


def to_typed_state(state: dict[str, Any]) -> ConversationState:
    return ConversationState.from_dict(state)
