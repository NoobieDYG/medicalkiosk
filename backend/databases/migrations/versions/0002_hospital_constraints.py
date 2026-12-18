"""Prevent cross-hospital references and enforce new queue identifiers."""

from alembic import op
import sqlalchemy as sa

revision = "0002_hospital_constraints"
down_revision = "0001_initial"

UNIQUE_CONSTRAINTS = (
    ("patients", "uq_patients_hospital_id", ["hospital_id", "id"]),
    ("patients", "uq_patients_hospital_phone", ["hospital_id", "phone"]),
    ("doctors", "uq_doctors_hospital_id", ["hospital_id", "id"]),
    ("visits", "uq_visits_hospital_id", ["hospital_id", "id"]),
    ("visits", "uq_visits_hospital_session", ["hospital_id", "intake_session_id"]),
    ("queue", "uq_queue_hospital_day_token", ["hospital_id", "service_date", "token_number"]),
)
FOREIGN_KEYS = (
    ("doctor_schedules", "doctors", "doctor_id", "fk_schedules_hospital_doctor"),
    ("visits", "patients", "patient_id", "fk_visits_hospital_patient"),
    ("visits", "doctors", "doctor_id", "fk_visits_hospital_doctor"),
    ("queue", "visits", "visit_id", "fk_queue_hospital_visit"),
    ("triage", "visits", "visit_id", "fk_triage_hospital_visit"),
)
INDEXES = (
    ("doctors", "ix_doctors_hospital_department", ["hospital_id", "department"]),
    ("icd_codes", "ix_icd_codes_hospital_code", ["hospital_id", "code"]),
)


def upgrade():
    op.add_column("visits", sa.Column("intake_session_id", sa.String(36)))
    # Legacy queue rows can have repeated numbers. Keep those numbers intact.
    op.add_column("queue", sa.Column("service_date", sa.Date()))
    for table, name, columns in UNIQUE_CONSTRAINTS:
        op.create_unique_constraint(name, table, columns)
    for child, parent, column, name in FOREIGN_KEYS:
        op.create_foreign_key(name, child, parent, ["hospital_id", column], ["hospital_id", "id"])
    for table, name, columns in INDEXES:
        op.create_index(name, table, columns)


def downgrade():
    for table, name, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
    for child, _, _, name in reversed(FOREIGN_KEYS):
        op.drop_constraint(name, child, type_="foreignkey")
    for table, name, _ in reversed(UNIQUE_CONSTRAINTS):
        op.drop_constraint(name, table, type_="unique")
    op.drop_column("queue", "service_date")
    op.drop_column("visits", "intake_session_id")
