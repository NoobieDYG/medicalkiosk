import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from dashboard.auth import ROLE_DOCTOR, create_access_token, hash_password, login_limiter
from dashboard.queue_bus import publish_queue_event, reset_queue_bus
from databases.db import get_db
from databases.migrate import apply_migrations, load_migrations
from databases.models import Doctors, Patients, Queue, Visits
from triage.protocol import API_VERSION
from triage.router import finalize_triage
from triage.stages import TriageStage


class StaffQueueWebSocketTests(unittest.TestCase):
    def setUp(self):
        self.secret_patch = patch.dict("os.environ", {"JWT_SECRET": "test-jwt-secret-that-is-at-least-32-chars"})
        self.secret_patch.start()
        self.settings_patch = patch(
            "dashboard.auth.settings",
            SimpleNamespace(
                jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
                jwt_expiry_minutes=60,
                login_max_attempts=5,
                login_lockout_seconds=900,
                refresh_token_expiry_days=14,
                hospital_id=1,
                redis_url="redis://127.0.0.1:6379/0",
                login_redis_limit=False,
            ),
        )
        self.settings_patch.start()
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with self.engine.begin() as conn:
            apply_migrations(conn, load_migrations())
        self.Session = sessionmaker(bind=self.engine, autocommit=False, autoflush=False)
        self.db = self.Session()
        self.db.add(
            Doctors(
                id=1,
                hospital_id=1,
                name="Dr Example",
                department="General Medicine",
                email="doctor@example.test",
                password_hash=hash_password("correct-password"),
                role=ROLE_DOCTOR,
            )
        )
        self.db.commit()
        login_limiter.reset()
        reset_queue_bus()

    def tearDown(self):
        reset_queue_bus()
        login_limiter.reset()
        self.settings_patch.stop()
        self.secret_patch.stop()
        self.db.close()
        self.engine.dispose()

    def _client(self):
        from app.main import app

        def override_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        return TestClient(app)

    def tearDownApp(self):
        from app.main import app

        app.dependency_overrides.pop(get_db, None)

    def _token(self):
        return create_access_token(1, role=ROLE_DOCTOR, hospital_id=1)

    def test_staff_queue_ws_requires_auth_message(self):
        client = self._client()
        try:
            with client.websocket_connect("/api/v1/doctor/ws/queue") as ws:
                ws.send_json({"api_version": API_VERSION, "type": "ping"})
                with self.assertRaises(Exception):
                    ws.receive_json()
        finally:
            self.tearDownApp()

    def test_staff_queue_ws_rejects_invalid_token(self):
        client = self._client()
        try:
            with client.websocket_connect("/api/v1/doctor/ws/queue") as ws:
                ws.send_json(
                    {"api_version": API_VERSION, "type": "auth", "access_token": "not-a-valid-token"}
                )
                error = ws.receive_json()
                self.assertEqual(error["type"], "error")
                self.assertEqual(error["code"], "unauthorized")
        finally:
            self.tearDownApp()

    def test_staff_queue_ws_rejects_disallowed_origin(self):
        client = self._client()
        try:
            with self.assertRaises(Exception):
                with client.websocket_connect(
                    "/api/v1/doctor/ws/queue",
                    headers={"origin": "https://evil.example"},
                ):
                    pass
        finally:
            self.tearDownApp()

    def test_staff_queue_ws_ready_and_token_event(self):
        client = self._client()
        try:
            with client.websocket_connect("/api/v1/doctor/ws/queue") as ws:
                ws.send_json(
                    {
                        "api_version": API_VERSION,
                        "type": "auth",
                        "access_token": self._token(),
                    }
                )
                ready = ws.receive_json()
                self.assertEqual(ready["api_version"], API_VERSION)
                self.assertEqual(ready["type"], "queue.ready")
                self.assertEqual(ready["hospital_id"], 1)

                publish_queue_event(
                    {
                        "type": "token.issued",
                        "hospital_id": 1,
                        "doctor_id": 1,
                        "visit_id": 7,
                        "token_number": 4,
                    }
                )
                update = ws.receive_json()
                self.assertEqual(update["type"], "queue.updated")
                self.assertEqual(update["reason"], "token.issued")
                self.assertEqual(update["visit_id"], 7)
                self.assertEqual(update["token_number"], 4)
                self.assertNotIn("patient_name", update)
                self.assertNotIn("event_id", update)
        finally:
            self.tearDownApp()

    def test_finalize_triage_publishes_token_issued(self):
        self.db.add(Patients(id=1, hospital_id=1, name="Synthetic", age=32, gender="other", phone="5550001111"))
        self.db.commit()
        state = {
            "stage": TriageStage.READY_TO_FINALIZE.value,
            "patient_id": 1,
            "hospital_id": 1,
            "kiosk_id": 1,
            "selected_doctor_id": 1,
            "department": "General Medicine",
            "symptom_data": {"symptom": "headache", "body_part": "head", "duration": "two days", "severity": 4},
            "messages": [],
        }
        with patch("triage.router.publish_queue_event") as published, patch(
            "triage.router.build_triage_impression",
            return_value="Patient reports headache. For doctor review only - not a diagnosis.",
        ):
            result = finalize_triage(self.db, "session-queue", state)
        self.assertEqual(result.token_number, 1)
        published.assert_called_once()
        payload = published.call_args.args[0]
        self.assertEqual(payload["type"], "token.issued")
        self.assertEqual(payload["doctor_id"], 1)
        self.assertEqual(payload["visit_id"], result.visit_id)
        self.assertEqual(payload["token_number"], 1)

    def test_complete_visit_publishes_queue_event(self):
        self.db.add(Patients(id=1, hospital_id=1, name="Synthetic", age=32, gender="other", phone="5550001111"))
        self.db.add(
            Visits(
                id=1,
                hospital_id=1,
                patient_id=1,
                doctor_id=1,
                slip_id="slip-queue",
                department="General Medicine",
            )
        )
        self.db.add(Queue(id=1, hospital_id=1, visit_id=1, token_number=1, status="waiting"))
        self.db.commit()
        client = self._client()
        try:
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor@example.test", "password": "correct-password"},
            ).json()
            headers = {"Authorization": f"Bearer {login['access_token']}"}
            with patch("dashboard.routes_doctor.publish_queue_event") as published:
                completed = client.post("/api/v1/doctor/visits/1/complete", headers=headers)
                self.assertEqual(completed.status_code, 200)
                published.assert_called_once()
                payload = published.call_args.args[0]
                self.assertEqual(payload["type"], "visit.completed")
                self.assertEqual(payload["visit_id"], 1)
                self.assertEqual(payload["token_number"], 1)
        finally:
            self.tearDownApp()


if __name__ == "__main__":
    unittest.main()
