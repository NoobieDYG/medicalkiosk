"""Add staff roles and audit logging."""

import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
name = "roles_and_audit_logs"

INDEXES = (
    ("ix_audit_logs_hospital_created", "audit_logs", "hospital_id, created_at"),
    ("ix_audit_logs_actor", "audit_logs", "actor_type, actor_id"),
    ("ix_audit_logs_action", "audit_logs", "action"),
)


def upgrade(connection) -> None:
    connection.execute(
        sa.text("ALTER TABLE doctors ADD COLUMN role VARCHAR(32) NOT NULL DEFAULT 'doctor'")
    )

    metadata = sa.MetaData()
    sa.Table(
        "audit_logs",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("actor_type", sa.String, nullable=False),
        sa.Column("actor_id", sa.Integer, nullable=True),
        sa.Column("action", sa.String, nullable=False),
        sa.Column("resource_type", sa.String, nullable=True),
        sa.Column("resource_id", sa.String, nullable=True),
        sa.Column("details", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    ).create(bind=connection, checkfirst=False)

    for index_name, table_name, columns in INDEXES:
        connection.execute(
            sa.text(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name} ({columns})")
        )
