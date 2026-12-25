import logging
from dataclasses import replace

from sqlalchemy.orm import Session

from config import settings
from doctor.doctors import get_available_doctors_by_department
from patient.patients import create_patient, get_patient_by_phone, update_patient_details
from routing.icd_routing import map_symptom_to_department
from triage.actions import ActionValidationError, validate_patient_update, validate_symptom_update
from triage.agent import (
    TriageTurnResult,
    answer_question,
    detect_emergency,
    normalize_phone,
    resolve_doctor_choice,
    understand_turn,
)
from triage.events import append_event, record_state_changes
from triage.prompts import extract_symptom_data, generate_ai_impression
from triage.protocol import metrics
from triage.stages import TriageStage
from triage.state import (
    ConversationState,
    DoctorOption,
    PatientFacts,
    doctor_option_to_dict,
    state_snapshot,
)

logger = logging.getLogger(__name__)

REQUIRED_SYMPTOM_FIELDS = ["symptom", "body_part", "duration", "severity"]
FOLLOW_UP_QUESTIONS = {
    "symptom": "Could you tell me what is bothering you today?",
    "body_part": "Which part of your body is affected?",
    "duration": "How long has this been going on?",
    "severity": "On a scale of 1 to 10, how bad is it?",
}
PATIENT_FIELD_QUESTIONS = {
    "phone": "Can I get your phone number to pull up your records?",
    "name": "I do not see that phone number in our records yet. What is your full name?",
    "age": "Thanks. What is your age?",
    "gender": "And your gender? You can say male, female, or other.",
}


def ensure_triage_state(state: dict) -> dict:
    """Normalize legacy/stored dict sessions at the storage boundary.

    Orchestration itself works on the frozen typed ``ConversationState`` model;
    this adapter only fills defaults for sessions created by older versions.
    """
    patient_data = state.setdefault("patient_data", {})
    patient_data.setdefault("name", state.get("pending_name"))
    patient_data.setdefault("age", state.get("pending_age"))
    patient_data.setdefault("gender", None)
    patient_data.setdefault("phone", state.get("pending_phone"))
    patient_data.setdefault("is_existing", False)

    symptom_data = state.setdefault("symptom_data", {})
    for field in REQUIRED_SYMPTOM_FIELDS:
        symptom_data.setdefault(field, None)
    symptom_data.setdefault("red_flags", [])

    state.setdefault("messages", [])
    state.setdefault("events", [])
    state.setdefault("doctor_options", [])
    state.setdefault("selected_doctor_id", None)
    state.setdefault("department", None)
    state.setdefault("icd_code", None)
    state.setdefault("ai_impression", None)
    state.setdefault("stage", TriageStage.GREETING.value)
    return state


def get_missing_fields(symptom_data) -> list:
    if isinstance(symptom_data, dict):
        return [field for field in REQUIRED_SYMPTOM_FIELDS if not symptom_data.get(field)]
    return [field for field in REQUIRED_SYMPTOM_FIELDS if not getattr(symptom_data, field, None)]


def get_missing_patient_fields(state) -> list:
    if isinstance(state, ConversationState):
        patient = state.patient
        patient_id = state.patient_id
    else:
        patient = state["patient_data"]
        patient_id = state.get("patient_id")
    if patient_id:
        return []

    def value_of(field: str):
        if isinstance(patient, PatientFacts):
            return getattr(patient, field, None)
        return patient.get(field)

    if not value_of("phone"):
        return ["phone"]
    return [field for field in ("name", "age", "gender") if not value_of(field)]


def build_triage_impression(symptom_data: dict) -> str:
    facts = ", ".join(f"{key}: {value}" for key, value in symptom_data.items() if value)
    if not facts:
        return "No symptom details were captured. For doctor review only - not a diagnosis."

    try:
        return generate_ai_impression(symptom_data)
    except Exception:
        logger.exception("AI impression generation failed; using deterministic fallback")
        return f"Patient reports {facts}. For doctor review only - not a diagnosis."


def _stage_for_missing_symptoms(missing: list) -> str:
    return TriageStage.COLLECTING_SYMPTOMS.value if missing else TriageStage.IDENTIFYING_PATIENT.value


def _doctor_options_dicts(current: ConversationState) -> list[dict]:
    return [doctor_option_to_dict(option) for option in current.doctor_options]


def _write_state(state: dict, current: ConversationState) -> None:
    """Serialize the typed state back to the session store's dict envelope."""
    updated = current.to_dict()
    state.update(updated)
    # Legacy fields kept for sessions that still read pending_* defaults.
    state["pending_phone"] = updated["patient_data"]["phone"]
    state["pending_name"] = updated["patient_data"]["name"]
    state["pending_age"] = updated["patient_data"]["age"]


def _finish(state: dict, before: dict, current: ConversationState, result: TriageTurnResult) -> TriageTurnResult:
    _write_state(state, current)
    record_state_changes(state, before, state_snapshot(state))
    return result


def _set_patient_from_record(current: ConversationState, patient) -> ConversationState:
    return replace(
        current,
        patient_id=patient.id,
        patient=PatientFacts(
            name=patient.name,
            age=patient.age,
            gender=patient.gender,
            phone=patient.phone,
            is_existing=True,
        ),
    )


def _apply_patient_updates(
    db: Session,
    current: ConversationState,
    updates: dict,
) -> tuple[ConversationState, list[str]]:
    changed: list[str] = []

    try:
        validated = validate_patient_update(updates)
    except ActionValidationError as exc:
        logger.warning("Rejected patient update: %s", exc)
        return current, changed

    patient = current.patient
    patient_id = current.patient_id

    phone = validated.phone
    if phone and phone != normalize_phone(patient.phone):
        patient = replace(patient, phone=phone)
        changed.append("phone")

        existing = get_patient_by_phone(db, phone, hospital_id=current.hospital_id)
        if existing:
            current = _set_patient_from_record(current, existing)
            patient = current.patient
            patient_id = current.patient_id
        elif not patient_id:
            patient_id = None
            patient = replace(patient, is_existing=False)

    for field in ("name", "age", "gender"):
        value = getattr(validated, field)
        if value is None or not value:
            continue
        if getattr(patient, field) != value:
            patient = replace(patient, **{field: value})
            changed.append(field)

    current = replace(current, patient=patient, patient_id=patient_id)

    if current.patient_id and changed:
        updated_patient = update_patient_details(
            db,
            current.patient_id,
            name=current.patient.name if "name" in changed else None,
            age=current.patient.age if "age" in changed else None,
            gender=current.patient.gender if "gender" in changed else None,
            phone=current.patient.phone if "phone" in changed else None,
            hospital_id=current.hospital_id,
        )
        if updated_patient is not None:
            current = _set_patient_from_record(current, updated_patient)

    return current, changed


def _apply_symptom_updates(current: ConversationState, updates: dict) -> tuple[ConversationState, list[str]]:
    changed: list[str] = []

    try:
        validated = validate_symptom_update(updates)
    except ActionValidationError as exc:
        logger.warning("Rejected symptom update: %s", exc)
        return current, changed

    symptom_updates = {}
    for field in REQUIRED_SYMPTOM_FIELDS:
        value = getattr(validated, field)
        if value is None or value == "":
            continue
        if getattr(current.symptoms, field) != value:
            symptom_updates[field] = value
            changed.append(field)

    if symptom_updates:
        current = replace(current, symptoms=replace(current.symptoms, **symptom_updates))
    return current, changed


def _fill_symptoms_with_extractor(
    current: ConversationState,
    user_message: str,
    analysis: dict,
) -> tuple[ConversationState, list[str]]:
    if analysis.get("question") or analysis.get("doctor_selection_number"):
        return current, []

    missing_before = get_missing_fields(current.symptoms)
    if not missing_before:
        return current, []

    try:
        extracted = extract_symptom_data(user_message)
    except Exception:
        logger.exception("Symptom extraction failed; continuing with turn analysis only")
        return current, []

    return _apply_symptom_updates(current, extracted)


def _maybe_create_patient(db: Session, current: ConversationState) -> ConversationState:
    if current.patient_id:
        return current

    if get_missing_patient_fields(current):
        return current

    patient = create_patient(
        db,
        name=current.patient.name,
        age=int(current.patient.age),
        gender=current.patient.gender,
        phone=current.patient.phone,
        hospital_id=current.hospital_id or settings.hospital_id,
    )
    current = _set_patient_from_record(current, patient)
    return replace(current, patient=replace(current.patient, is_existing=False))


def _recommend_doctors(
    db: Session,
    state: dict,
    current: ConversationState,
) -> tuple[ConversationState, str, list[dict]]:
    symptom = current.symptoms.symptom or ""
    body_part = current.symptoms.body_part or ""

    department, icd_code = map_symptom_to_department(
        db, symptom, body_part, hospital_id=current.hospital_id
    )
    current = replace(
        current,
        department=department,
        icd_code=icd_code,
        ai_impression=build_triage_impression(
            {
                "symptom": current.symptoms.symptom,
                "body_part": current.symptoms.body_part,
                "duration": current.symptoms.duration,
                "severity": current.symptoms.severity,
                "red_flags": list(current.symptoms.red_flags),
            }
        ),
    )
    append_event(state, "department_recommended", department=department, icd_code=icd_code)

    doctors = get_available_doctors_by_department(
        db, department, hospital_id=current.hospital_id
    )
    if not doctors:
        current = replace(current, stage=TriageStage.RECOMMENDING_DOCTOR.value, doctor_options=())
        append_event(state, "doctor_options_presented", options=[])
        return current, f"No {department} doctors are available right now. Please speak to the front desk.", []

    options = tuple(
        DoctorOption(
            id=doctor.id,
            name=doctor.name,
            specialty=doctor.department,
            available=bool(doctor.available),
        )
        for doctor in doctors
    )
    current = replace(current, stage=TriageStage.AWAITING_DOCTOR_CHOICE.value, doctor_options=options)
    option_dicts = _doctor_options_dicts(current)
    append_event(state, "doctor_options_presented", options=option_dicts)
    options_text = "\n".join(f"{index + 1}. Dr. {doctor.name}" for index, doctor in enumerate(doctors))
    reply = (
        f"Based on what you shared, I recommend {department}. "
        f"Here are the available doctors:\n{options_text}\nWhich one would you prefer?"
    )
    return current, reply, option_dicts


def recommend_doctors(db: Session, state: dict):
    """Backwards-compatible dict wrapper; orchestrator uses ``_recommend_doctors``."""
    ensure_triage_state(state)
    current = ConversationState.from_dict(state)
    current, reply, options = _recommend_doctors(db, state, current)
    _write_state(state, current)
    return reply, options


def _next_step(
    db: Session,
    state: dict,
    current: ConversationState,
) -> tuple[ConversationState, TriageTurnResult]:
    missing_symptoms = get_missing_fields(current.symptoms)
    if missing_symptoms:
        current = replace(current, stage=_stage_for_missing_symptoms(missing_symptoms))
        return current, TriageTurnResult(reply=FOLLOW_UP_QUESTIONS[missing_symptoms[0]])

    missing_patient = get_missing_patient_fields(current)
    if missing_patient:
        current = replace(current, stage=TriageStage.IDENTIFYING_PATIENT.value)
        return current, TriageTurnResult(reply=PATIENT_FIELD_QUESTIONS[missing_patient[0]])

    current = _maybe_create_patient(db, current)

    if current.selected_doctor_id:
        current = replace(current, stage=TriageStage.READY_TO_FINALIZE.value)
        return current, TriageTurnResult(
            reply="Great. Confirm when you are ready and I will issue your token."
        )

    if not current.doctor_options:
        current, reply, doctor_options = _recommend_doctors(db, state, current)
        return current, TriageTurnResult(reply=reply, doctor_options=doctor_options)

    current = replace(current, stage=TriageStage.AWAITING_DOCTOR_CHOICE.value)
    return current, TriageTurnResult(
        reply="Which doctor would you prefer from the list?",
        doctor_options=_doctor_options_dicts(current),
    )


def _select_doctor(state: dict, current: ConversationState, doctor: dict) -> ConversationState:
    event_type = "doctor_selection_changed" if current.selected_doctor_id else "doctor_selected"
    append_event(state, event_type, doctor_id=doctor["id"])
    return replace(
        current,
        selected_doctor_id=doctor["id"],
        stage=TriageStage.READY_TO_FINALIZE.value,
    )


EMERGENCY_REPLY = (
    "Some of what you described may need urgent attention. "
    "This kiosk cannot assess emergencies. Please alert the nearest hospital staff member immediately. "
    "A staff member needs to help you before normal kiosk routing can continue."
)


def _escalate_emergency(
    state: dict,
    before: dict,
    current: ConversationState,
) -> TriageTurnResult:
    append_event(state, "urgent_indicator_detected")
    append_event(state, "staff_escalation_requested")
    current = replace(current, stage=TriageStage.EMERGENCY_ESCALATION.value)
    metrics.record_escalation()
    return _finish(state, before, current, TriageTurnResult(reply=EMERGENCY_REPLY))


def process_turn(db: Session, state: dict, user_message: str) -> TriageTurnResult:
    ensure_triage_state(state)
    before = state_snapshot(state)
    current = ConversationState.from_dict(state)
    append_event(state, "patient_message_received", message_length=len(user_message))

    if current.stage == TriageStage.EMERGENCY_ESCALATION.value:
        return TriageTurnResult(reply=EMERGENCY_REPLY)
    if detect_emergency(user_message):
        return _escalate_emergency(state, before, current)

    analysis = understand_turn(user_message, state)

    current, _ = _apply_patient_updates(db, current, analysis.get("patient_updates") or {})
    current, symptom_changes = _apply_symptom_updates(
        current, analysis.get("symptom_updates") or {}
    )
    current, extracted_changes = _fill_symptoms_with_extractor(current, user_message, analysis)
    symptom_changes.extend(extracted_changes)

    if symptom_changes:
        # A new complaint or body area can change routing. Details such as
        # duration and severity refresh the impression but retain the choice.
        routing_changed = any(field in {"symptom", "body_part"} for field in symptom_changes)
        if routing_changed:
            current = replace(
                current,
                doctor_options=(),
                selected_doctor_id=None,
                department=None,
                icd_code=None,
            )
        current = replace(current, ai_impression=None)

    doctor_choice = resolve_doctor_choice(
        analysis, user_message, _doctor_options_dicts(current)
    )

    if analysis.get("needs_urgent_attention"):
        return _escalate_emergency(state, before, current)

    if analysis.get("wants_doctor_change"):
        current = replace(current, selected_doctor_id=None)
        if doctor_choice:
            current = _select_doctor(state, current, doctor_choice)
            return _finish(
                state,
                before,
                current,
                TriageTurnResult(
                    reply=(
                        f"Great, Dr. {doctor_choice['name']} is selected. "
                        "Confirm when you are ready and I will issue your token."
                    )
                ),
            )
        if current.doctor_options:
            current = replace(current, stage=TriageStage.AWAITING_DOCTOR_CHOICE.value)
            return _finish(
                state,
                before,
                current,
                TriageTurnResult(
                    reply="Of course. Which doctor would you like instead?",
                    doctor_options=_doctor_options_dicts(current),
                ),
            )
        current, reply, doctor_options = _recommend_doctors(db, state, current)
        return _finish(
            state,
            before,
            current,
            TriageTurnResult(reply=reply, doctor_options=doctor_options),
        )

    if doctor_choice and current.doctor_options:
        current = _select_doctor(state, current, doctor_choice)
        return _finish(
            state,
            before,
            current,
            TriageTurnResult(
                reply=(
                    f"Great, Dr. {doctor_choice['name']} is selected. "
                    "Confirm when you are ready and I will issue your token."
                )
            ),
        )

    if analysis.get("wants_finalize") and current.selected_doctor_id and current.patient_id:
        current = replace(current, stage=TriageStage.READY_TO_FINALIZE.value)
        return _finish(
            state,
            before,
            current,
            TriageTurnResult(reply="Done, I am issuing your token now.", finalize_requested=True),
        )

    if analysis.get("question"):
        answer = answer_question(analysis["question"], state)
        current, next_step = _next_step(db, state, current)
        if current.selected_doctor_id:
            return _finish(
                state,
                before,
                current,
                TriageTurnResult(
                    reply=f"{answer} Your doctor selection is still saved. Say confirm when you are ready for your token.",
                    doctor_options=next_step.doctor_options,
                    finalize_requested=next_step.finalize_requested,
                ),
            )
        if next_step.reply:
            answer = f"{answer} {next_step.reply}"
        return _finish(
            state,
            before,
            current,
            TriageTurnResult(
                reply=answer,
                doctor_options=next_step.doctor_options,
                finalize_requested=next_step.finalize_requested,
            ),
        )

    current, result = _next_step(db, state, current)
    return _finish(state, before, current, result)


def process_message(db: Session, state: dict, user_message: str):
    result = process_turn(db, state, user_message)
    return result.reply, result.doctor_options
