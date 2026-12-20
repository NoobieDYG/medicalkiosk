import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from databases.migrate import apply_migrations, load_migrations
from databases.models import AuditLog, Triage, Visits
from databases.retention import run_retention


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        with self.engine.begin() as conn:
            apply_migrations(conn, load_migrations())
            conn.execute(text("INSERT INTO patients (id, hospital_id, name) VALUES (1, 1, 'Synthetic')"))
            conn.execute(
                text(
                    "INSERT INTO doctors (id, hospital_id, name, department, email) "
                    "VALUES (1, 1, 'Dr A', 'General Medicine', 'a@example.test')"
                )
            )
        self.now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        self.old = self.now - timedelta(days=90)
        self.new = self.now - timedelta(days=5)

        with Session(self.engine) as db:
            old_visit = Visits(
                id=1,
                hospital_id=1,
                patient_id=1,
                doctor_id=1,
                symptom_summary="old summary",
                ai_impression="old impression",
                diagnosis="keep diagnosis",
                created_at=self.old,
                completed_at=self.old,
                slip_id="slip-old",
            )
            new_visit = Visits(
                id=2,
                hospital_id=1,
                patient_id=1,
                doctor_id=1,
                symptom_summary="new summary",
                ai_impression="new impression",
                created_at=self.new,
                completed_at=self.new,
                slip_id="slip-new",
            )
            db.add_all(
                [
                    old_visit,
                    new_visit,
                    Triage(hospital_id=1, visit_id=1, conversation_json=[{"role": "patient"}], created_at=self.old),
                    Triage(hospital_id=1, visit_id=2, conversation_json=[{"role": "patient"}], created_at=self.new),
                    AuditLog(
                        hospital_id=1,
                        actor_type="staff",
                        actor_id=1,
                        action="visit.viewed",
                        resource_type="visit",
                        resource_id="1",
                        created_at=self.old,
                    ),
                    AuditLog(
                        hospital_id=1,
                        actor_type="staff",
                        actor_id=1,
                        action="visit.viewed",
                        resource_type="visit",
                        resource_id="2",
                        created_at=self.new,
                    ),
                ]
            )
            db.commit()

    def tearDown(self):
        self.engine.dispose()

    def test_dry_run_reports_candidates_without_changing_data(self):
        with Session(self.engine) as db:
            results = run_retention(db, conversation_days=30, intake_summary_days=30, audit_days=30, apply=False, now=self.now)
            self.assertEqual(
                {r.category: r.candidates for r in results},
                {"conversations": 1, "intake_summaries": 1, "audit_logs": 1},
            )
            self.assertTrue(all(r.affected == 0 for r in results))
            self.assertEqual(db.query(Triage).count(), 2)
            self.assertEqual(db.query(AuditLog).count(), 2)
            self.assertIsNotNone(db.get(Visits, 1).symptom_summary)

    def test_apply_purges_old_conversations_and_redacts_old_completed_summaries(self):
        with Session(self.engine) as db:
            results = run_retention(db, conversation_days=30, intake_summary_days=30, audit_days=30, apply=True, now=self.now)
            self.assertEqual(
                {r.category: r.affected for r in results},
                {"conversations": 1, "intake_summaries": 1, "audit_logs": 1},
            )

            triage_ids = [row.visit_id for row in db.query(Triage).all()]
            self.assertEqual(triage_ids, [2])

            old_visit = db.get(Visits, 1)
            self.assertIsNone(old_visit.symptom_summary)
            self.assertIsNone(old_visit.ai_impression)
            self.assertEqual(old_visit.diagnosis, "keep diagnosis")

            new_visit = db.get(Visits, 2)
            self.assertEqual(new_visit.symptom_summary, "new summary")
            self.assertEqual(new_visit.ai_impression, "new impression")

            remaining_audit = db.query(AuditLog).all()
            self.assertEqual(len(remaining_audit), 1)
            self.assertEqual(remaining_audit[0].resource_id, "2")

    def test_zero_days_disables_category(self):
        with Session(self.engine) as db:
            results = run_retention(db, conversation_days=0, intake_summary_days=0, audit_days=0, apply=True, now=self.now)
            self.assertTrue(all(r.skipped for r in results))
            self.assertEqual(db.query(Triage).count(), 2)
            self.assertEqual(db.query(AuditLog).count(), 2)


if __name__ == "__main__":
    unittest.main()
