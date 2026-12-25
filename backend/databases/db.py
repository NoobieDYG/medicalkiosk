from contextlib import contextmanager
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

DATABASE_URL = os.getenv('DATABASE_URL')
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not configured")

SQL_ECHO = os.getenv("SQL_ECHO", "false").strip().lower() in {"1", "true", "yes", "on"}
engine = create_engine(DATABASE_URL, echo=SQL_ECHO)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


class Base(DeclarativeBase):
    pass


@contextmanager
def atomic_transaction(db: Session):
    """Commit one unit of work atomically, rolling back on any failure."""
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise


def init_db():
    # Development convenience wrapper: production upgrades run the same
    # versioned migration runner via `python -m databases.migrate upgrade`.
    from .migrate import apply_migrations

    with engine.begin() as conn:
        applied = apply_migrations(conn)
    print("Applied migrations: " + (", ".join(applied) or "none (already up to date)"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
