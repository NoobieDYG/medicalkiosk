import unittest
from dataclasses import FrozenInstanceError

from triage.events import (
    ConversationEvent,
    append_event,
    make_event,
    project_conversation_state,
    project_events,
    record_state_changes,
)
from triage.state import ConversationState, PatientFacts, state_snapshot


class TriageEventTests(unittest.TestCase):
    def test_projection_applies_patient_and_workflow_corrections(self):
        initial = {
            "patient_data": {"name": "Aman", "age": 30},
            "symptom_data": {"severity": 4},
            "stage": "collecting_symptoms",
        }
        events = []
        events.append({"type": "patient_fact_corrected", "data": {"section": "patient_data", "field": "age", "value": 31}})
        events.append({"type": "workflow_state_changed", "data": {"field": "stage", "value": "ready_to_finalize"}})

        projected = project_events(initial, events)

        self.assertEqual(projected["patient_data"]["age"], 31)
        self.assertEqual(projected["stage"], "ready_to_finalize")

    def test_state_changes_record_corrections_without_losing_previous_value(self):
        state = {"events": []}
        before = state_snapshot(
            {
                "patient_data": {"name": "Aman"},
                "symptom_data": {"severity": 4},
                "stage": "collecting_symptoms",
            }
        )
        after = state_snapshot(
            {
                "patient_data": {"name": "Aman Khan"},
                "symptom_data": {"severity": 6},
                "stage": "collecting_symptoms",
            }
        )

        record_state_changes(state, before, after)

        self.assertEqual(len(state["events"]), 2)
        self.assertEqual(state["events"][0]["data"]["previous"], "Aman")
        self.assertEqual(state["events"][1]["data"]["value"], 6)

    def test_append_event_keeps_event_data_isolated(self):
        state = {}
        details = {"field": "age"}
        append_event(state, "patient_fact_proposed", **details)
        details["field"] = "phone"

        self.assertEqual(state["events"][0]["data"]["field"], "age")

    def test_typed_event_is_immutable_and_rejects_unknown_types(self):
        event = make_event("doctor_selected", doctor_id=7)
        with self.assertRaises(FrozenInstanceError):
            event.type = "token_issued"
        with self.assertRaises(TypeError):
            event.data["doctor_id"] = 9
        with self.assertRaises(ValueError):
            ConversationEvent(type="arbitrary_tool_call")

    def test_projection_handles_typed_workflow_events_and_typed_state(self):
        initial = ConversationState(patient=PatientFacts(name="Synthetic"))
        events = [
            make_event("department_recommended", department="Cardiology", icd_code="I20.9"),
            make_event("doctor_options_presented", options=[{"id": 4, "name": "Dr. Example"}]),
            make_event("doctor_selected", doctor_id=4),
            make_event("symptom_fact_added", field="severity", value=7),
            make_event("token_issued", token_number=12),
        ]

        projected = project_conversation_state(initial, events)

        self.assertEqual(projected.department, "Cardiology")
        self.assertEqual(projected.icd_code, "I20.9")
        self.assertEqual(projected.doctor_options[0].name, "Dr. Example")
        self.assertEqual(projected.selected_doctor_id, 4)
        self.assertEqual(projected.symptoms.severity, 7)
        self.assertEqual(projected.token_number, 12)
        self.assertEqual(projected.stage, "done")
        self.assertTrue(projected.patient == PatientFacts(name="Synthetic"))

    def test_typed_state_round_trips_through_dict_adapter(self):
        legacy = {
            "patient_data": {"name": "Synthetic", "age": 33, "gender": "other", "phone": "5550001111", "is_existing": True},
            "symptom_data": {"symptom": "cough", "body_part": "chest", "duration": "two days", "severity": 4, "red_flags": []},
            "doctor_options": [{"id": 2, "name": "Dr. Example"}],
            "selected_doctor_id": 2,
            "stage": "ready_to_finalize",
            "department": "General Medicine",
            "hospital_id": 1,
        }

        typed = ConversationState.from_dict(legacy)
        self.assertEqual(typed.patient.name, "Synthetic")
        self.assertEqual(typed.symptoms.duration, "two days")
        self.assertEqual(typed.doctor_options[0].id, 2)
        self.assertEqual(typed.to_dict()["patient_data"]["phone"], "5550001111")


if __name__ == "__main__":
    unittest.main()
