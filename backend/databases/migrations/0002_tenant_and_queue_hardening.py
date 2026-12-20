"""Add tenant indexes, unique patient identity, and service-day queue tokens."""

import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
name = "tenant_and_queue_hardening"

INDEXES = (
    ("ix_patients_hospital_id", "patients", "hospital_id"),
    ("ix_doctors_hospital_department", "doctors", "hospital_id, department"),
    ("ix_doctor_schedules_hospital_doctor", "doctor_schedules", "hospital_id, doctor_id"),
    ("ix_visits_hospital_doctor", "visits", "hospital_id, doctor_id"),
    ("ix_visits_hospital_patient", "visits", "hospital_id, patient_id"),
    ("ix_queue_hospital_service_date_status", "queue", "hospital_id, service_date, status"),
    ("ix_triage_hospital_visit", "triage", "hospital_id, visit_id"),
    ("ix_icd_codes_hospital_code", "icd_codes", "hospital_id, code"),
)


def upgrade(connection) -> None:
    is_postgres = connection.dialect.name == "postgresql"

    connection.execute(sa.text("ALTER TABLE queue ADD COLUMN service_date DATE"))
    if is_postgres:
        connection.execute(
            sa.text(
                "UPDATE queue SET service_date = COALESCE(CAST(created_at AS DATE), CURRENT_DATE) "
                "WHERE service_date IS NULL"
            )
        )
        connection.execute(sa.text("ALTER TABLE queue ALTER COLUMN service_date SET NOT NULL"))
        connection.execute(sa.text("ALTER TABLE queue ALTER COLUMN service_date SET DEFAULT CURRENT_DATE"))
        connection.execute(
            sa.text(
                "ALTER TABLE patients ADD CONSTRAINT uq_patients_hospital_phone "
                "UNIQUE (hospital_id, phone)"
            )
        )
        connection.execute(
            sa.text(
                "ALTER TABLE queue ADD CONSTRAINT uq_queue_hospital_service_date_token "
                "UNIQUE (hospital_id, service_date, token_number)"
            )
        )
    else:
        # SQLite cannot add constraints with ALTER TABLE; unique indexes
        # enforce the same rules in local development and tests.
        connection.execute(
            sa.text(
                "UPDATE queue SET service_date = COALESCE(date(created_at), date('now')) "
                "WHERE service_date IS NULL"
            )
        )
        connection.execute(
            sa.text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_patients_hospital_phone "
                "ON patients (hospital_id, phone)"
            )
        )
        connection.execute(
            sa.text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_queue_hospital_service_date_token "
                "ON queue (hospital_id, service_date, token_number)"
            )
        )

    for index_name, table_name, columns in INDEXES:
        connection.execute(
            sa.text(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name} ({columns})")
        )
