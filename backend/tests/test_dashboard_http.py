import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config import settings
from dashboard.auth import ROLE_DOCTOR, hash_password, login_limiter
from databases.db import get_db
from databases.migrate import apply_migrations, load_migrations
from databases.models import AuditLog, Doctors, Patients, Queue, Visits


class DashboardHttpTests(unittest.TestCase):
    def setUp(self):
        self.secret_patch = patch.dict("os.environ", {"JWT_SECRET": "test-jwt-secret-that-is-at-least-32-chars"})
        self.secret_patch.start()
        self.settings_patch = patch("dashboard.auth.settings", SimpleNamespace(
            jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
            jwt_expiry_minutes=60,
            login_max_attempts=5,
            login_lockout_seconds=900,
            refresh_token_expiry_days=14,
            hospital_id=1,
            redis_url="redis://127.0.0.1:6379/0",
            login_redis_limit=False,
        ))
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

    def tearDown(self):
        login_limiter.reset()
        self.settings_patch.stop()
        self.secret_patch.stop()
        self.db.close()
        self.engine.dispose()

    def _client(self):
        from app.main import app

        settings = self.settings_patch.new
        self.settings_patch2 = patch("dashboard.routes_doctor.settings", settings)
        self.settings_patch2.start()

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
        self.settings_patch2.stop()

    def test_login_refresh_rotation_reuse_detection_and_logout(self):
        client = self._client()
        try:
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor@example.test", "password": "correct-password"},
            )
            self.assertEqual(login.status_code, 200)
            body = login.json()
            self.assertIn("access_token", body)
            self.assertIn("refresh_token", body)
            self.assertEqual(body["expires_in"], settings.jwt_expiry_minutes * 60)

            refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
            self.assertEqual(refreshed.status_code, 200)
            rotated = refreshed.json()
            self.assertNotEqual(rotated["refresh_token"], body["refresh_token"])
            me = client.get("/api/v1/doctor/me", headers={"Authorization": f"Bearer {rotated['access_token']}"})
            self.assertEqual(me.status_code, 200)

            # Replaying the rotated token must fail and revoke the new token family.
            reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
            self.assertEqual(reuse.status_code, 401)
            after_reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": rotated["refresh_token"]})
            self.assertEqual(after_reuse.status_code, 401)

            relogin = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor@example.test", "password": "correct-password"},
            ).json()
            logout = client.post("/api/v1/auth/logout", json={"refresh_token": relogin["refresh_token"]})
            self.assertEqual(logout.status_code, 200)
            revoked = client.post("/api/v1/auth/refresh", json={"refresh_token": relogin["refresh_token"]})
            self.assertEqual(revoked.status_code, 401)
        finally:
            self.tearDownApp()

    def test_legacy_unversioned_routes_are_not_served(self):
        client = self._client()
        try:
            legacy = client.post("/auth/login", json={"email": "doctor@example.test", "password": "correct-password"})
            self.assertEqual(legacy.status_code, 404)
        finally:
            self.tearDownApp()

    def test_http_bruteforce_lockout_returns_429_with_retry_after(self):
        client = self._client()
        try:
            for _ in range(settings.login_max_attempts):
                response = client.post(
                    "/api/v1/auth/login",
                    json={"email": "doctor@example.test", "password": "wrong"},
                )
                self.assertEqual(response.status_code, 401)
            locked = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor@example.test", "password": "correct-password"},
            )
            self.assertEqual(locked.status_code, 429)
            self.assertIn("Retry-After", locked.headers)
        finally:
            self.tearDownApp()

    def test_password_change_revokes_refresh_tokens(self):
        client = self._client()
        try:
            body = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor@example.test", "password": "correct-password"},
            ).json()
            changed = client.post(
                "/api/v1/doctor/me/password",
                headers={"Authorization": f"Bearer {body['access_token']}"},
                json={"old_password": "correct-password", "new_password": "new-correct-password"},
            )
            self.assertEqual(changed.status_code, 200)
            refresh = client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
            self.assertEqual(refresh.status_code, 401)
        finally:
            self.tearDownApp()

    def test_public_slip_is_versioned(self):
        self.db.add(Patients(id=1, hospital_id=1, name="Synthetic", age=32, gender="other", phone="5550001111"))
        self.db.add(Visits(id=1, hospital_id=1, patient_id=1, doctor_id=1, slip_id="slip-1", department="General Medicine"))
        self.db.add(Queue(id=1, hospital_id=1, visit_id=1, token_number=1, status="waiting"))
        self.db.commit()
        client = self._client()
        try:
            response = client.get("/api/v1/slip/slip-1")
            self.assertEqual(response.status_code, 410)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        finally:
            self.tearDownApp()

    def test_slip_update_and_completion_roll_back_if_audit_write_fails(self):
        from dashboard import routes_doctor

        self.db.add(Patients(id=1, hospital_id=1, name="Synthetic", age=32, gender="other", phone="5550001111"))
        self.db.add(
            Visits(
                id=1,
                hospital_id=1,
                patient_id=1,
                doctor_id=1,
                slip_id="slip-atomic",
                department="General Medicine",
                diagnosis="Original",
            )
        )
        self.db.add(Queue(id=1, hospital_id=1, visit_id=1, token_number=1, status="waiting"))
        self.db.commit()
        doctor = self.db.get(Doctors, 1)

        with patch.object(routes_doctor, "record_audit_event", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaises(RuntimeError):
                routes_doctor.save_slip_section(
                    1,
                    routes_doctor.SlipUpdate(diagnosis="Changed"),
                    doctor=doctor,
                    db=self.db,
                )
            with self.assertRaises(RuntimeError):
                routes_doctor.complete_visit(1, doctor=doctor, db=self.db)

        self.db.expire_all()
        visit = self.db.get(Visits, 1)
        self.assertEqual(visit.diagnosis, "Original")
        self.assertIsNone(visit.completed_at)
        self.assertEqual(visit.status, "waiting")
        self.assertEqual(self.db.query(Queue).filter_by(id=1).one().status, "waiting")
        self.assertEqual(self.db.query(AuditLog).count(), 0)

    def test_doctor_completes_and_loads_slip_for_printing(self):
        self.db.add(Patients(id=1, hospital_id=1, name="Synthetic", age=32, gender="other", phone="5550001111"))
        self.db.add(Visits(id=1, hospital_id=1, patient_id=1, doctor_id=1, slip_id="slip-print", department="General Medicine"))
        self.db.add(Queue(id=1, hospital_id=1, visit_id=1, token_number=1, status="waiting"))
        self.db.commit()
        client = self._client()
        try:
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor@example.test", "password": "correct-password"},
            ).json()
            headers = {"Authorization": f"Bearer {login['access_token']}"}

            opened = client.get("/api/v1/doctor/visits/1", headers=headers)
            self.assertEqual(opened.status_code, 200)
            self.assertEqual(opened.json()["slip"]["status"], "open")

            saved = client.patch(
                "/api/v1/doctor/visits/1/slip",
                headers=headers,
                json={
                    "diagnosis": "Viral fever",
                    "follow_ups": "Review in 3 days",
                    "prescription": "Rest and fluids",
                },
            )
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json()["diagnosis"], "Viral fever")

            completed = client.post("/api/v1/doctor/visits/1/complete", headers=headers)
            self.assertEqual(completed.status_code, 200)
            slip = completed.json()["slip"]
            self.assertEqual(slip["status"], "completed")
            self.assertEqual(slip["diagnosis"], "Viral fever")
            self.assertEqual(slip["follow_ups"], "Review in 3 days")
            self.assertEqual(slip["prescription"], "Rest and fluids")

            printed = client.get("/api/v1/doctor/visits/1", headers=headers)
            self.assertEqual(printed.status_code, 200)
            self.assertEqual(printed.json()["slip"], slip)
            self.db.expire_all()
            self.assertEqual(self.db.query(Queue).filter_by(id=1).one().status, "completed")

            locked = client.patch(
                "/api/v1/doctor/visits/1/slip",
                headers=headers,
                json={"diagnosis": "Changed"},
            )
            self.assertEqual(locked.status_code, 409)

            self.assertEqual(client.post("/api/v1/public/documents/session", json={"token": "x"}).status_code, 404)
            self.assertEqual(client.get("/api/v1/kiosk/channel-bindings/current").status_code, 404)
        finally:
            self.tearDownApp()


if __name__ == "__main__":
    unittest.main()
