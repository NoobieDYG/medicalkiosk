import unittest
from copy import deepcopy
from datetime import datetime, time
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from databases.migrate import apply_migrations, load_migrations
from databases.models import AuditLog, DoctorSchedules, Doctors, Patients, Queue, Triage, Visits
from triage import session as session_store
from triage.agent import default_turn_analysis
from triage.logic import process_turn
from triage.router import finalize_triage
from triage.stages import TriageStage


def make_analysis(**overrides):
    analysis = deepcopy(default_turn_analysis())
    for key, value in overrides.items():
        if key in {"patient_updates", "symptom_updates"}:
            analysis[key].update(value)
        else:
            analysis[key] = value
    return analysis


class FullTriageFlowIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        with self.engine.begin() as conn:
            apply_migrations(conn, load_migrations())
        self.db = Session(self.engine)
        self.fixed_now = datetime(2026, 12, 21, 10, 0, 0)  # Monday
        self.db.add(
            Doctors(
                id=1,
                hospital_id=1,
                name="Asha Rao",
                department="General Medicine",
                available=True,
                email="asha@example.test",
            )
        )
        self.db.add(
            Doctors(
                id=2,
                hospital_id=2,
                name="Other Hospital Doctor",
                department="General Medicine",
                available=True,
                email="other@example.test",
            )
        )
        self.db.add(
            DoctorSchedules(
                hospital_id=1,
                doctor_id=1,
                day_of_week=self.fixed_now.weekday(),
                start_time=time(9, 0),
                end_time=time(17, 0),
            )
        )
        self.db.commit()
        session_store._redis_available = False
        session_store._memory_sessions.clear()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        session_store._memory_sessions.clear()
        session_store._redis_available = None

    def _run_flow(self, phone, name):
        state = session_store.get_session(session_store.create_session(hospital_id=1, kiosk_id=1))
        turns = {
            "I have a headache for two days": make_analysis(
                symptom_updates={"symptom": "headache", "body_part": "head", "duration": "two days", "severity": 5}
            ),
            phone: make_analysis(patient_updates={"phone": phone}),
            name: make_analysis(patient_updates={"name": name}),
            "34": make_analysis(patient_updates={"age": 34}),
            "female": make_analysis(patient_updates={"gender": "female"}),
            "doctor 1": make_analysis(doctor_selection_number=1),
            "confirm": make_analysis(wants_finalize=True),
        }

        def fake_understand(message, _state):
            return turns[message]

        with patch("triage.logic.understand_turn", side_effect=fake_understand), patch(
            "triage.logic.generate_ai_impression",
            return_value="Patient reports headache. For doctor review only - not a diagnosis.",
        ), patch("doctor.doctors.datetime") as fake_datetime:
            fake_datetime.now.return_value = self.fixed_now
            for message in turns:
                result = process_turn(self.db, state, message)

            self.assertTrue(result.finalize_requested)
            self.assertEqual(state["stage"], TriageStage.READY_TO_FINALIZE.value)
            self.assertEqual([option["name"] for option in state["doctor_options"]], ["Asha Rao"])
            self.assertEqual(state["doctor_options"][0].get("specialty"), "General Medicine")
            self.assertTrue(state["doctor_options"][0].get("available"))
            result = finalize_triage(self.db, state_session_id(state), state)
            return result, state

    def test_full_intake_flow_allocates_sequential_service_day_tokens(self):
        first, first_state = self._run_flow("5550001111", "Synthetic One")
        second, _ = self._run_flow("5550002222", "Synthetic Two")

        self.assertEqual((first.token_number, second.token_number), (1, 2))
        self.assertEqual(first.doctor_name, "Asha Rao")
        self.assertEqual(first.department, "General Medicine")
        self.assertEqual(self.db.query(Visits).count(), 2)
        self.assertEqual(self.db.query(Queue).count(), 2)
        self.assertEqual(self.db.query(Triage).count(), 2)
        self.assertEqual(self.db.query(Patients).count(), 2)
        self.assertTrue(all(visit.hospital_id == 1 for visit in self.db.query(Visits).all()))
        self.assertTrue(all(row.hospital_id == 1 for row in self.db.query(Queue).all()))
        issued_events = self.db.query(AuditLog).filter(AuditLog.action == "token.issued").all()
        self.assertEqual(len(issued_events), 2)
        self.assertTrue(all(event.actor_type == "kiosk" for event in issued_events))

        event_types = {event["type"] for event in first_state["events"]}
        self.assertTrue(
            {
                "patient_message_received",
                "department_recommended",
                "doctor_options_presented",
                "doctor_selected",
                "patient_fact_corrected",
                "symptom_fact_corrected",
                "workflow_state_changed",
            }
            <= event_types
        )

    def _finalize_state(self) -> dict:
        patient = Patients(
            hospital_id=1,
            name="Synthetic Rollback",
            age=34,
            gender="female",
            phone="5550003333",
        )
        self.db.add(patient)
        self.db.commit()
        return {
            "stage": TriageStage.READY_TO_FINALIZE.value,
            "messages": [{"role": "patient", "text": "synthetic"}],
            "patient_id": patient.id,
            "symptom_data": {"symptom": "fever", "duration": "two days", "red_flags": []},
            "department": "General Medicine",
            "icd_code": None,
            "doctor_options": [{"id": 1, "name": "Asha Rao"}],
            "selected_doctor_id": 1,
            "hospital_id": 1,
            "kiosk_id": 1,
        }

    def test_finalize_failure_rolls_back_visit_queue_triage_and_audit(self):
        state = self._finalize_state()
        with patch("triage.router.build_triage_impression", return_value="Synthetic impression"), patch(
            "triage.router._next_queue_token", side_effect=RuntimeError("queue unavailable")
        ):
            with self.assertRaises(RuntimeError):
                finalize_triage(self.db, "session-failure", state)

        self.assertEqual(self.db.query(Visits).count(), 0)
        self.assertEqual(self.db.query(Queue).count(), 0)
        self.assertEqual(self.db.query(Triage).count(), 0)
        self.assertEqual(self.db.query(AuditLog).count(), 0)

    def test_finalize_audit_failure_rolls_back_every_write(self):
        state = self._finalize_state()
        with patch("triage.router.build_triage_impression", return_value="Synthetic impression"), patch(
            "triage.router.record_audit_event", side_effect=RuntimeError("audit unavailable")
        ):
            with self.assertRaises(RuntimeError):
                finalize_triage(self.db, "session-audit-failure", state)

        self.assertEqual(self.db.query(Visits).count(), 0)
        self.assertEqual(self.db.query(Queue).count(), 0)
        self.assertEqual(self.db.query(Triage).count(), 0)
        self.assertEqual(self.db.query(AuditLog).count(), 0)

    def test_deterministic_emergency_escalation_blocks_routing_before_llm(self):
        state = session_store.get_session(session_store.create_session(hospital_id=1, kiosk_id=1))
        with patch("triage.logic.understand_turn") as understand:
            result = process_turn(self.db, state, "I have chest pain and cannot breathe")
            self.assertIn("alert the nearest hospital staff", result.reply)
            self.assertEqual(state["stage"], TriageStage.EMERGENCY_ESCALATION.value)
            self.assertFalse(result.finalize_requested)
            self.assertTrue(any(event["type"] == "staff_escalation_requested" for event in state["events"]))

            follow_up = process_turn(self.db, state, "hello")
            self.assertIn("alert the nearest hospital staff", follow_up.reply)
            understand.assert_not_called()


def state_session_id(state):
    # The state dict carries its session id only in the store; match the
    # most recent in-memory session that references this state object.
    for session_id, (_, stored_state) in session_store._memory_sessions.items():
        if stored_state is state:
            return session_id
    raise AssertionError("Session state was not saved in the session store")


if __name__ == "__main__":
    unittest.main()
