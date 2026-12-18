"""Store emergency handoffs and staff clearance."""

from alembic import op
import sqlalchemy as sa

revision = "0003_staff_escalations"
down_revision = "0002_hospital_constraints"


def upgrade():
    op.create_table(
        "staff_escalations",
        sa.Column("session_id", sa.String(36), primary_key=True),
        sa.Column("hospital_id", sa.Integer, nullable=False),
        sa.Column("kiosk_id", sa.Integer),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("cleared_at", sa.DateTime),
        sa.Column("cleared_by", sa.Integer, sa.ForeignKey("doctors.id")),
    )
    op.create_index("ix_staff_escalations_hospital_id", "staff_escalations", ["hospital_id"])


def downgrade():
    op.drop_table("staff_escalations")
