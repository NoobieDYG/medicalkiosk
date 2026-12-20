"""End-to-end checks against real PostgreSQL, Redis, and Ollama.

Skipped unless ``RUN_REAL_SERVICE_TESTS=1`` is set and the process is started
with real ``DATABASE_URL`` / ``REDIS_URL`` values pointing at disposable
services (for example the Docker Compose stack). Run with::

    RUN_REAL_SERVICE_TESTS=1 DATABASE_URL=postgresql+psycopg2://... \
    REDIS_URL=redis://127.0.0.1:6379/0 JWT_SECRET=<32+ chars> \
    PYTHONPATH=. python -m unittest tests.test_real_services_integration -v

The database must be dedicated to tests; the suite applies migrations and
seeds synthetic rows in the configured hospital (``HOSPITAL_ID``).
"""

import json
import os
import threading
import unittest
from copy import deepcopy
from datetime import datetime, time, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from databases.migrate import apply_migrations, load_migrations, status
from triage.agent import default_turn_analysis

RUN_REAL = os.getenv("RUN_REAL_SERVICE_TESTS") == "1"


def make_analysis(**overrides):
    analysis = deepcopy(default_turn_analysis())
    for key, value in overrides.items():
        if key in {"patient_updates", "symptom_updates"}:
            analysis[key].update(value)
        else:
            analysis[key] = value
    return analysis


@unittest.skipUnless(RUN_REAL, "Set RUN_REAL_SERVICE_TESTS=1 with real PostgreSQL/Redis/Ollama")
class RealServiceIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from databases.db import engine

        if engine.dialect.name != "postgresql":
            raise unittest.SkipTest("Real-service suite requires a PostgreSQL DATABASE_URL")
        cls.engine = engine
        with engine.begin() as conn:
            apply_migrations(conn, load_migrations())

    def setUp(self):
        from databases.db import SessionLocal
        from databases.models import Doctors, DoctorSchedules
        from triage import session as session_store

        session_store._redis_available = None
        session_store._memory_sessions.clear()
        self.db = SessionLocal()
        now = datetime.now()
        self.doctor = Doctors(
            hospital_id=int(os.getenv("HOSPITAL_ID", "1")),
            name="Real Service Synthetic Doctor",
            department="General Medicine",
            available=True,
            email=f"real-{os.getpid()}-{now.timestamp()}@example.test",
        )
        self.db.add(self.doctor)
        self.db.flush()
        self.db.add(
            DoctorSchedules(
                hospital_id=self.doctor.hospital_id,
                doctor_id=self.doctor.id,
                day_of_week=now.weekday(),
                start_time=time(0, 0),
                end_time=time(23, 59, 59),
            )
        )
        self.db.commit()
        self.doctor_id = self.doctor.id
        self.doctor_name = self.doctor.name
        self.hospital_id = self.doctor.hospital_id

    def tearDown(self):
        from triage import session as session_store

        self.db.close()
        session_store._memory_sessions.clear()
        session_store._redis_available = None

    def test_health_readiness_and_metrics_against_real_services(self):
        from app.main import app

        client = TestClient(app)
        health = client.get("/health")
        self.assertEqual(health.status_code, 200)
        checks = health.json()["checks"]
        self.assertTrue(checks["database"]["ok"], checks)
        self.assertTrue(checks["redis"]["ok"], checks)
        self.assertTrue(checks["llm"]["ok"], checks)
        ready = client.get("/ready")
        self.assertEqual(ready.status_code, 200, ready.text)
        metrics = client.get("/metrics")
        self.assertEqual(metrics.status_code, 200)
        self.assertIn("kiosk_http_requests_total", metrics.text)

    def test_full_http_intake_uses_redis_sessions_and_postgres(self):
        from app.main import app
        from databases.db import SessionLocal
        from databases.models import Queue, Visits
        from triage import session as session_store

        client = TestClient(app)
        start = client.post("/api/v1/triage/start")
        self.assertEqual(start.status_code, 200, start.text)
        session_id = start.json()["session_id"]

        # Session must actually live in Redis now, not just process memory.
        self.assertTrue(session_store.redis_client.exists(f"{session_store.SESSION_KEY_PREFIX}{session_id}"))
        self.assertGreater(session_store.redis_client.ttl(f"{session_store.SESSION_KEY_PREFIX}{session_id}"), 0)

        turns = {
            "I have a headache for two days": make_analysis(
                symptom_updates={"symptom": "headache", "body_part": "head", "duration": "for two days", "severity": 5}
            ),
            "5550003333": make_analysis(patient_updates={"phone": "5550003333"}),
            "Synthetic Real": make_analysis(patient_updates={"name": "Synthetic Real"}),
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
        ):
            for message in turns:
                response = client.post(
                    "/api/v1/triage/message",
                    json={"session_id": session_id, "message": message},
                )
                self.assertEqual(response.status_code, 200, response.text)
            ended = client.post("/api/v1/triage/end", json={"session_id": session_id})
        self.assertEqual(ended.status_code, 200, ended.text)
        body = ended.json()
        self.assertIn("token_number", body)
        self.assertEqual(body["doctor_name"], self.doctor_name)

        with SessionLocal() as db:
            self.assertIsNotNone(db.query(Visits).filter(Visits.id == body["visit_id"]).first())
            queue = db.query(Queue).filter(Queue.visit_id == body["visit_id"]).first()
            self.assertIsNotNone(queue)
            self.assertEqual(queue.hospital_id, self.hospital_id)

    def test_concurrent_finalization_allocates_unique_sequential_tokens(self):
        from config import settings
        from databases.db import SessionLocal
        from databases.models import Patients
        from triage.router import finalize_triage

        with SessionLocal() as db:
            patients = []
            for index in range(2):
                patient = Patients(
                    hospital_id=self.hospital_id,
                    name=f"Synthetic Concurrent {index}",
                    age=30,
                    gender="other",
                    phone=f"55577{os.getpid() % 100000:05d}{index}",
                )
                db.add(patient)
                db.flush()
                patients.append(patient.id)
            db.commit()

        results = []
        errors = []

        def worker(patient_id, token_suffix):
            try:
                with SessionLocal() as db:
                    state = {
                        "stage": "ready_to_finalize",
                        "messages": [{"role": "patient", "text": "synthetic"}],
                        "patient_id": patient_id,
                        "symptom_data": {
                            "symptom": "headache",
                            "body_part": "head",
                            "duration": "one day",
                            "severity": 3,
                            "red_flags": [],
                        },
                        "department": "General Medicine",
                        "icd_code": None,
                        "doctor_options": [{"id": self.doctor_id, "name": self.doctor_name}],
                        "selected_doctor_id": self.doctor_id,
                        "hospital_id": self.hospital_id,
                        "kiosk_id": 1,
                    }
                    results.append(finalize_triage(db, token_suffix, state).token_number)
            except Exception as exc:  # pragma: no cover - surfaced by assertion
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(patients[i], f"real-thread-{os.getpid()}-{i}-{datetime.now().timestamp()}"))
            for i in range(2)
        ]
        with patch("triage.router.build_triage_impression", return_value="Synthetic."):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual(len(set(results)), 2)
        self.assertEqual(max(results) - min(results), 1)

    def test_websocket_flow_with_real_session_store(self):
        from app.main import app

        client = TestClient(app)
        with patch("triage.ws_router.synthesize_speech", return_value=b"RIFF"), patch(
            "triage.ws_router.transcribe_audio", return_value="hello"
        ):
            with client.websocket_connect(
                f"/api/v1/triage/ws/kiosk/{self.hospital_id}/1",
                headers={"origin": "http://localhost:5173"},
            ) as ws:
                greeting = ws.receive_json()
                self.assertEqual(greeting["type"], "assistant_text")
                ws.receive()
                ws.send_json({"api_version": "v1", "type": "message", "text": "I cannot breathe"})
                first = ws.receive_json()
                second = ws.receive_json()
                self.assertEqual(first["stage"], "emergency_escalation")
                self.assertEqual(second["type"], "emergency_escalation")


if __name__ == "__main__":
    unittest.main()
