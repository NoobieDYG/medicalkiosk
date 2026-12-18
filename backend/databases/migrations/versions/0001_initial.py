"""Baseline schema from the original development initializer."""

from alembic import op

revision = "0001_initial"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
CREATE TABLE doctors (
	id SERIAL NOT NULL,
	hospital_id INTEGER NOT NULL,
	name VARCHAR,
	department VARCHAR,
	phone VARCHAR(15),
	available BOOLEAN,
	email VARCHAR,
	password_hash VARCHAR,
	PRIMARY KEY (id),
	UNIQUE (email)
)
    """)
    op.execute("""
CREATE TABLE icd_codes (
	id SERIAL NOT NULL,
	hospital_id INTEGER NOT NULL,
	code VARCHAR NOT NULL,
	description VARCHAR NOT NULL,
	department VARCHAR NOT NULL,
	embedding VECTOR(512),
	PRIMARY KEY (id)
)
    """)
    op.execute("""
CREATE TABLE patients (
	id SERIAL NOT NULL,
	hospital_id INTEGER NOT NULL,
	name VARCHAR,
	age INTEGER,
	gender VARCHAR,
	phone VARCHAR(15),
	created_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id)
)
    """)
    op.execute("""
CREATE TABLE doctor_schedules (
	id SERIAL NOT NULL,
	hospital_id INTEGER NOT NULL,
	doctor_id INTEGER NOT NULL,
	day_of_week INTEGER NOT NULL,
	start_time TIME WITHOUT TIME ZONE NOT NULL,
	end_time TIME WITHOUT TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(doctor_id) REFERENCES doctors (id)
)
    """)
    op.execute("""
CREATE TABLE visits (
	id SERIAL NOT NULL,
	hospital_id INTEGER NOT NULL,
	kiosk_id INTEGER,
	patient_id INTEGER NOT NULL,
	doctor_id INTEGER NOT NULL,
	symptom_summary VARCHAR,
	department VARCHAR,
	icd_code VARCHAR,
	ai_impression VARCHAR,
	status VARCHAR,
	created_at TIMESTAMP WITHOUT TIME ZONE,
	diagnosis TEXT,
	follow_ups TEXT,
	prescription TEXT,
	slip_id VARCHAR,
	completed_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(patient_id) REFERENCES patients (id),
	FOREIGN KEY(doctor_id) REFERENCES doctors (id)
)
    """)
    op.execute("""
CREATE TABLE queue (
	id SERIAL NOT NULL,
	hospital_id INTEGER NOT NULL,
	visit_id INTEGER NOT NULL,
	token_number INTEGER,
	status VARCHAR,
	created_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(visit_id) REFERENCES visits (id)
)
    """)
    op.execute("""
CREATE TABLE triage (
	id SERIAL NOT NULL,
	hospital_id INTEGER NOT NULL,
	visit_id INTEGER NOT NULL,
	conversation_json JSON,
	created_at TIMESTAMP WITHOUT TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(visit_id) REFERENCES visits (id)
)
    """)
    op.execute("""
CREATE INDEX ix_doctors_id ON doctors (id)
    """)
    op.execute("""
CREATE INDEX ix_doctors_name ON doctors (name)
    """)
    op.execute("""
CREATE INDEX ix_icd_codes_code ON icd_codes (code)
    """)
    op.execute("""
CREATE INDEX ix_patients_id ON patients (id)
    """)
    op.execute("""
CREATE INDEX ix_patients_name ON patients (name)
    """)
    op.execute("""
CREATE INDEX ix_doctor_schedules_doctor_id ON doctor_schedules (doctor_id)
    """)
    op.execute("""
CREATE INDEX ix_visits_doctor_id ON visits (doctor_id)
    """)
    op.execute("""
CREATE INDEX ix_visits_id ON visits (id)
    """)
    op.execute("""
CREATE INDEX ix_visits_patient_id ON visits (patient_id)
    """)
    op.execute("""
CREATE UNIQUE INDEX ix_visits_slip_id ON visits (slip_id)
    """)
    op.execute("""
CREATE INDEX ix_queue_status ON queue (status)
    """)
    op.execute("""
CREATE INDEX ix_queue_visit_id ON queue (visit_id)
    """)
    op.execute("""
CREATE INDEX ix_triage_visit_id ON triage (visit_id)
    """)


def downgrade():
    op.drop_table("triage")
    op.drop_table("queue")
    op.drop_table("visits")
    op.drop_table("doctor_schedules")
    op.drop_table("patients")
    op.drop_table("icd_codes")
    op.drop_table("doctors")
