"""Prune configured intake material for the deployment's hospital."""

import datetime
import os

from sqlalchemy import delete, update

from config import settings
from databases.db import SessionLocal
from databases.models import StaffEscalation, Triage, Visits


def prune() -> dict[str, int]:
    now = datetime.datetime.now(datetime.UTC)
    results = {}
    with SessionLocal.begin() as db:
        for env, model, timestamp, values in (
            ("TRIAGE_RETENTION_DAYS", Triage, Triage.created_at, None),
            ("SUMMARY_RETENTION_DAYS", Visits, Visits.completed_at, {"ai_impression": None, "symptom_summary": None}),
            ("ESCALATION_RETENTION_DAYS", StaffEscalation, StaffEscalation.cleared_at, None),
        ):
            days = os.getenv(env)
            if days is None:
                continue
            days = int(days)
            if days < 1:
                raise ValueError(f"{env} must be positive")
            cutoff = (now - datetime.timedelta(days=days)).replace(tzinfo=None)
            statement = delete(model) if values is None else update(model).where(
                Visits.ai_impression.is_not(None) | Visits.symptom_summary.is_not(None)
            ).values(**values)
            results[env] = db.execute(statement.where(
                model.hospital_id == settings.hospital_id, timestamp < cutoff,
            )).rowcount
    return results


if __name__ == "__main__":
    print(prune())
