import os
import unittest
from datetime import datetime, time
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.main import app
from config import settings
from databases.db import Base, get_db
from databases.models import Doctors, DoctorSchedules, Patients, Queue, Triage, Visits
from triage.stages import TriageStage


class IntakeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add(Doctors(id=1, hospital_id=settings.hospital_id, name="Synthetic Doctor",
                           department="General Medicine", available=True))
            db.flush()
            db.add(DoctorSchedules(doctor_id=1, hospital_id=settings.hospital_id,
                                   day_of_week=datetime.now().weekday(),
                                   start_time=time.min, end_time=time.max))
            db.commit()

        def database():
            with Session(self.engine) as db:
                yield db

        app.dependency_overrides[get_db] = database
        for target, value in (
            ("triage.session.MEMORY_ONLY", True),
            ("triage.ws_router.synthesize_speech", b"voice"),
            ("triage.logic.extract_symptom_data", {}),
        ):
            mock = patch(target, new=value) if target.endswith("MEMORY_ONLY") else patch(target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(self.engine.dispose)

    def test_http_completes_confirmed_booking(self):
        from triage.agent import default_turn_analysis

        turn = default_turn_analysis()
        turn["patient_updates"] = {"name": "Synthetic Patient", "age": 24, "gender": "other", "phone": "5550101234"}
        turn["symptom_updates"] = {"symptom": "headache", "body_part": "head", "duration": "one day", "severity": 4}
        with patch("triage.logic.understand_turn", return_value=turn):
            start = self.client.post("/api/v1/triage/start")
            self.assertEqual(start.status_code, 200)
            session = {key: start.json()[key] for key in ("session_id", "session_token")}
            intake = self.client.post("/api/v1/triage/message", json={**session, "message": "Synthetic intake"})
            self.assertEqual(intake.json()["stage"], TriageStage.AWAITING_DOCTOR_CHOICE.value)
            with Session(self.engine) as db:
                self.assertEqual(db.query(Patients).count(), 0)
            self.assertEqual(self.client.post("/api/v1/triage/end", json=session).status_code, 400)

            turn["doctor_selection_number"] = 1
            self.client.post("/api/v1/triage/message", json={**session, "message": "Doctor one"})
            result = self.client.post("/api/v1/triage/end", json=session)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["token_number"], 1)
        slip = self.client.get(f'/api/v1/slip/{result.json()["slip_id"]}').json()
        self.assertEqual(set(slip), {"token_number", "status"})
        with Session(self.engine) as db:
            self.assertEqual(db.query(Visits).count(), 1)
            self.assertEqual(db.query(Queue).count(), 1)
            self.assertEqual(db.query(Triage).one().conversation_json["events"][-1]["type"], "token_issued")

    def test_websocket_malformed_frame_and_emergency_handoff(self):
        with patch("triage.logic.understand_turn") as extractor:
            with self.client.websocket_connect(f"/api/v1/ws/kiosk/{settings.hospital_id}/{settings.kiosk_id}") as client:
                self.assertEqual(client.receive_json()["stage"], "greeting")
                client.receive_bytes()
                client.send_text("[]")
                self.assertEqual(client.receive_json()["type"], "error")
                client.send_json({"type": "message", "text": "I have chest pain"})
                self.assertEqual(client.receive_json()["stage"], "staff_handoff")
                client.receive_bytes()
                client.send_json({"type": "end"})
                self.assertEqual(client.receive_json()["type"], "error")
            extractor.assert_not_called()


    def test_websocket_rejects_cross_hospital_scope(self):
        from starlette.websockets import WebSocketDisconnect

        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect(f"/api/v1/ws/kiosk/{settings.hospital_id + 1}/{settings.kiosk_id}"):
                self.fail("Unexpected connection to another hospital")

    def test_staff_token_is_hospital_scoped_and_password_versioned(self):
        from dashboard.auth import create_access_token, hash_password
        from types import SimpleNamespace

        with patch("dashboard.auth.settings", SimpleNamespace(jwt_secret="s" * 32, hospital_id=settings.hospital_id)):
            with Session(self.engine) as db:
                doctor = db.get(Doctors, 1)
                doctor.password_hash = hash_password("old synthetic password")
                db.commit()
                token = create_access_token(doctor)
                other_hospital_token = create_access_token(SimpleNamespace(
                    id=doctor.id, hospital_id=doctor.hospital_id + 1, password_hash=doctor.password_hash,
                ))

            response = self.client.get("/api/v1/doctor/me", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(response.status_code, 200)
            response = self.client.get("/api/v1/doctor/me", headers={"Authorization": f"Bearer {other_hospital_token}"})
            self.assertEqual(response.status_code, 401)

            with Session(self.engine) as db:
                db.get(Doctors, 1).password_hash = hash_password("new synthetic password")
                db.commit()
            response = self.client.get("/api/v1/doctor/me", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(response.status_code, 401)
