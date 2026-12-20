"""Add rotating refresh tokens for staff sessions."""

import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
name = "refresh_tokens"

INDEXES = (
    ("ix_refresh_tokens_doctor", "refresh_tokens", "doctor_id"),
    ("ix_refresh_tokens_token_hash", "refresh_tokens", "token_hash"),
)


def upgrade(connection) -> None:
    metadata = sa.MetaData()
    sa.Table(
        "refresh_tokens",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("doctor_id", sa.Integer, nullable=False),
        sa.Column("token_hash", sa.String, nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("revoked_at", sa.DateTime, nullable=True),
        sa.Column("replaced_by_hash", sa.String, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    ).create(bind=connection, checkfirst=False)

    for index_name, table_name, columns in INDEXES:
        connection.execute(
            sa.text(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name} ({columns})")
        )
