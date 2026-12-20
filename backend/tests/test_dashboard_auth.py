import unittest
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from dashboard.audit import record_audit_event, sanitize_audit_details
from dashboard.auth import (
    ROLE_DOCTOR,
    ROLE_HOSPITAL_ADMIN,
    ROLE_SECURITY_AUDITOR,
    LoginRateLimiter,
    create_access_token,
    get_current_doctor,
    hash_password,
    login_limiter,
    require_roles,
)
from dashboard.routes_doctor import LoginRequest, login
from databases.migrate import apply_migrations, load_migrations
from databases.models import AuditLog, Doctors


def test_settings(**overrides):
    values = dict(
        jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
        jwt_expiry_minutes=60,
        login_max_attempts=3,
        login_lockout_seconds=600,
        hospital_id=1,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class DashboardAuthTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        with self.engine.begin() as conn:
            apply_migrations(conn, load_migrations())
        self.db = Session(self.engine)
        self.doctor = Doctors(
            id=1,
            hospital_id=1,
            name="Dr Example",
            department="General Medicine",
            email="doctor@example.test",
            password_hash=hash_password("correct-password"),
            role=ROLE_DOCTOR,
        )
        self.admin = Doctors(
            id=2,
            hospital_id=1,
            name="Admin Example",
            department=None,
            email="admin@example.test",
            password_hash=hash_password("admin-password"),
            role=ROLE_HOSPITAL_ADMIN,
        )
        self.auditor = Doctors(
            id=3,
            hospital_id=1,
            name="Auditor Example",
            department=None,
            email="audit@example.test",
            password_hash=hash_password("audit-password"),
            role=ROLE_SECURITY_AUDITOR,
        )
        self.db.add_all([self.doctor, self.admin, self.auditor])
        self.db.commit()
        login_limiter.reset()

    def tearDown(self):
        login_limiter.reset()
        self.db.close()
        self.engine.dispose()

    def test_access_token_contains_short_lived_role_and_hospital_claims(self):
        with patch("dashboard.auth.settings", test_settings()):
            token = create_access_token(
                self.doctor.id,
                role=self.doctor.role,
                hospital_id=self.doctor.hospital_id,
            )
            payload = jwt.decode(token, "test-jwt-secret-that-is-at-least-32-chars", algorithms=["HS256"])

        self.assertEqual(payload["sub"], "1")
        self.assertEqual(payload["role"], ROLE_DOCTOR)
        self.assertEqual(payload["hospital_id"], 1)
        self.assertLessEqual(payload["exp"] - payload["iat"], 60 * 60 + 1)

    def test_role_mismatched_token_is_rejected(self):
        with patch("dashboard.auth.settings", test_settings()):
            token = create_access_token(self.doctor.id, role=ROLE_SECURITY_AUDITOR, hospital_id=1)
            creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
            with self.assertRaises(HTTPException) as ctx:
                get_current_doctor(creds=creds, db=self.db)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_require_roles_enforces_allowed_roles(self):
        doctor_only = require_roles(ROLE_DOCTOR)
        self.assertIs(doctor_only(doctor=self.doctor), self.doctor)
        with self.assertRaises(HTTPException) as ctx:
            doctor_only(doctor=self.auditor)
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(ValueError):
            require_roles("unknown_role")

    def test_login_rate_limiter_locks_and_resets_after_window(self):
        limiter = LoginRateLimiter()
        self.assertFalse(limiter.record_failure("key", now=100.0, max_attempts=2, lockout_seconds=60))
        self.assertEqual(limiter.retry_after("key", now=100.0), 0)
        self.assertTrue(limiter.record_failure("key", now=101.0, max_attempts=2, lockout_seconds=60))
        self.assertEqual(limiter.retry_after("key", now=102.0), 59)
        self.assertEqual(limiter.retry_after("key", now=162.0), 0)
        limiter.clear("key")
        self.assertEqual(limiter.retry_after("key", now=102.0), 0)

    def test_login_records_audit_events_and_locks_out_after_failures(self):
        settings = test_settings()
        with patch("dashboard.auth.settings", settings), patch("dashboard.routes_doctor.settings", settings):
            response = login(LoginRequest(email="doctor@example.test", password="correct-password"), self.db)
            self.assertEqual(response["doctor"]["role"], ROLE_DOCTOR)
            self.assertTrue(response["access_token"])

            for _ in range(2):
                with self.assertRaises(HTTPException) as ctx:
                    login(LoginRequest(email="doctor@example.test", password="wrong"), self.db)
                self.assertEqual(ctx.exception.status_code, 401)

            with self.assertRaises(HTTPException) as ctx:
                login(LoginRequest(email="doctor@example.test", password="wrong"), self.db)
            self.assertEqual(ctx.exception.status_code, 401)

            with self.assertRaises(HTTPException) as ctx:
                login(LoginRequest(email="doctor@example.test", password="correct-password"), self.db)
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertIn("Retry-After", ctx.exception.headers)

        actions = [row.action for row in self.db.query(AuditLog).filter(AuditLog.action.like("auth.%")).all()]
        self.assertEqual(actions.count("auth.login_succeeded"), 1)
        self.assertEqual(actions.count("auth.login_failed"), 3)

    def test_redis_backed_login_limiter_shares_state_across_instances(self):
        class FakeRedis:
            def __init__(self):
                self.strings = {}
                self.ttls = {}

            def get(self, key):
                return self.strings.get(key)

            def ttl(self, key):
                return self.ttls.get(key, -2) if key in self.strings else -2

            def incr(self, key):
                self.strings[key] = int(self.strings.get(key, 0)) + 1
                return self.strings[key]

            def expire(self, key, seconds):
                if key in self.strings:
                    self.ttls[key] = seconds

            def setex(self, key, seconds, value):
                self.strings[key] = value
                self.ttls[key] = seconds

            def delete(self, *keys):
                for key in keys:
                    self.strings.pop(key, None)
                    self.ttls.pop(key, None)

        fake = FakeRedis()
        worker_a = LoginRateLimiter(client=fake)
        worker_b = LoginRateLimiter(client=fake)
        self.assertFalse(worker_a.record_failure("doctor@example.test", max_attempts=2, lockout_seconds=60))
        self.assertTrue(worker_b.record_failure("doctor@example.test", max_attempts=2, lockout_seconds=60))
        self.assertEqual(worker_b.retry_after("doctor@example.test"), 60)
        self.assertEqual(worker_a.retry_after("doctor@example.test"), 60)
        worker_a.clear("doctor@example.test")
        self.assertEqual(worker_b.retry_after("doctor@example.test"), 0)

    def test_audit_details_drop_patient_identifiers(self):
        clean = sanitize_audit_details({"phone": "5550001111", "fields": ["diagnosis"], "ok": True})
        self.assertEqual(clean, {"fields": ["diagnosis"], "ok": True})
        event = record_audit_event(
            self.db,
            action="visit.viewed",
            hospital_id=1,
            actor_type="staff",
            actor_id=1,
            resource_type="visit",
            resource_id=5,
            details={"name": "Synthetic", "role": "doctor"},
        )
        self.assertEqual(event.details, {"role": "doctor"})


if __name__ == "__main__":
    unittest.main()
