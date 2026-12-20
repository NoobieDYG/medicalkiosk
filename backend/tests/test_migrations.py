import unittest

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from databases.migrate import MigrationError, apply_migrations, load_migrations, stamp, status


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        self.migrations = load_migrations()

    def tearDown(self):
        self.engine.dispose()

    def test_fresh_database_applies_all_migrations_and_is_idempotent(self):
        with self.engine.begin() as conn:
            applied = apply_migrations(conn, self.migrations)
        self.assertEqual(applied, ["0001", "0002", "0003", "0004"])

        with self.engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            self.assertTrue({"patients", "doctors", "visits", "queue", "triage", "icd_codes", "audit_logs", "refresh_tokens"} <= tables)
            queue_columns = {col["name"] for col in inspect(conn).get_columns("queue")}
            self.assertIn("service_date", queue_columns)
            doctor_columns = {col["name"] for col in inspect(conn).get_columns("doctors")}
            self.assertIn("role", doctor_columns)
            queue_indexes = {idx["name"] for idx in inspect(conn).get_indexes("queue")}
            self.assertIn("ix_queue_hospital_service_date_status", queue_indexes)

        with self.engine.begin() as conn:
            self.assertEqual(apply_migrations(conn, self.migrations), [])
            applied_revisions, pending = status(conn, self.migrations)
        self.assertEqual(applied_revisions, {"0001", "0002", "0003", "0004"})
        self.assertEqual(pending, [])

    def test_patient_phone_is_unique_within_hospital(self):
        with self.engine.begin() as conn:
            apply_migrations(conn, self.migrations)

        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO patients (hospital_id, name, phone) "
                    "VALUES (1, 'Synthetic One', '5550001111')"
                )
            )
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO patients (hospital_id, name, phone) "
                        "VALUES (1, 'Synthetic Two', '5550001111')"
                    )
                )

        # The same phone in a different hospital remains valid.
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO patients (hospital_id, name, phone) "
                    "VALUES (2, 'Synthetic Three', '5550001111')"
                )
            )

    def test_queue_token_is_unique_per_hospital_and_service_date(self):
        with self.engine.begin() as conn:
            apply_migrations(conn, self.migrations)
            conn.execute(text("INSERT INTO patients (id, hospital_id, name) VALUES (1, 1, 'Synthetic')"))
            conn.execute(
                text("INSERT INTO doctors (id, hospital_id, name, department, email) VALUES (1, 1, 'Dr A', 'General Medicine', 'a@example.test')")
            )
            conn.execute(
                text(
                    "INSERT INTO visits (id, hospital_id, patient_id, doctor_id, slip_id) "
                    "VALUES (1, 1, 1, 1, 'slip-1'), (2, 1, 1, 1, 'slip-2')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO queue (hospital_id, visit_id, token_number, status, service_date) "
                    "VALUES (1, 1, 1, 'waiting', '2026-12-20')"
                )
            )

        with self.assertRaises(IntegrityError):
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO queue (hospital_id, visit_id, token_number, status, service_date) "
                        "VALUES (1, 2, 1, 'waiting', '2026-12-20')"
                    )
                )

        # Next service date starts a fresh sequence.
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO queue (hospital_id, visit_id, token_number, status, service_date) "
                    "VALUES (1, 2, 1, 'waiting', '2026-12-21')"
                )
            )

    def test_existing_unstamped_schema_requires_stamp(self):
        with self.engine.begin() as conn:
            self.migrations[0].upgrade(conn)
        with self.assertRaises(MigrationError):
            with self.engine.begin() as conn:
                apply_migrations(conn, self.migrations)

        with self.engine.begin() as conn:
            self.assertTrue(stamp(conn, "0001", self.migrations))
        with self.engine.begin() as conn:
            self.assertEqual(apply_migrations(conn, self.migrations), ["0002", "0003", "0004"])
            self.assertFalse(stamp(conn, "0001", self.migrations))


if __name__ == "__main__":
    unittest.main()
