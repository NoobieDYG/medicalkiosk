"""Baseline schema matching the pre-migration SQLAlchemy models."""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0001"
down_revision = None
name = "baseline"


def upgrade(connection) -> None:
    is_postgres = connection.dialect.name == "postgresql"
    if is_postgres:
        connection.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))

    embedding_type = Vector(512) if is_postgres else sa.Text()

    metadata = sa.MetaData()

    sa.Table(
        "patients",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("name", sa.String, index=True),
        sa.Column("age", sa.Integer),
        sa.Column("gender", sa.String),
        sa.Column("phone", sa.VARCHAR(15)),
        sa.Column("created_at", sa.DateTime),
    )

    sa.Table(
        "doctors",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("name", sa.String, index=True),
        sa.Column("department", sa.String),
        sa.Column("phone", sa.VARCHAR(15)),
        sa.Column("available", sa.Boolean),
        sa.Column("email", sa.String, unique=True),
        sa.Column("password_hash", sa.String),
    )

    sa.Table(
        "doctor_schedules",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("doctor_id", sa.Integer, sa.ForeignKey("doctors.id"), nullable=False, index=True),
        sa.Column("day_of_week", sa.Integer, nullable=False),
        sa.Column("start_time", sa.Time, nullable=False),
        sa.Column("end_time", sa.Time, nullable=False),
    )

    sa.Table(
        "visits",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("kiosk_id", sa.Integer),
        sa.Column("patient_id", sa.Integer, sa.ForeignKey("patients.id"), nullable=False, index=True),
        sa.Column("doctor_id", sa.Integer, sa.ForeignKey("doctors.id"), nullable=False, index=True),
        sa.Column("symptom_summary", sa.String),
        sa.Column("department", sa.String),
        sa.Column("icd_code", sa.String),
        sa.Column("ai_impression", sa.String),
        sa.Column("status", sa.String),
        sa.Column("created_at", sa.DateTime),
        sa.Column("diagnosis", sa.Text),
        sa.Column("follow_ups", sa.Text),
        sa.Column("prescription", sa.Text),
        sa.Column("slip_id", sa.String, unique=True, index=True),
        sa.Column("completed_at", sa.DateTime),
    )

    sa.Table(
        "queue",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("visit_id", sa.Integer, sa.ForeignKey("visits.id"), nullable=False, index=True),
        sa.Column("token_number", sa.Integer),
        sa.Column("status", sa.String, index=True),
        sa.Column("created_at", sa.DateTime),
    )

    sa.Table(
        "triage",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("visit_id", sa.Integer, sa.ForeignKey("visits.id"), nullable=False, index=True),
        sa.Column("conversation_json", sa.JSON),
        sa.Column("created_at", sa.DateTime),
    )

    sa.Table(
        "icd_codes",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("code", sa.String, nullable=False, index=True),
        sa.Column("description", sa.String, nullable=False),
        sa.Column("department", sa.String, nullable=False),
        sa.Column("embedding", embedding_type),
    )

    metadata.create_all(bind=connection, checkfirst=False)
