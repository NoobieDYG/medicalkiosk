"""Configurable retention cleanup for conversation and intake-summary data."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from config import settings
from databases.models import AuditLog, Triage, Visits


@dataclass
class RetentionResult:
    category: str
    days: int
    cutoff: str | None
    candidates: int
    affected: int
    applied: bool
    skipped: bool = False


def _cutoff(days: int, now: datetime) -> datetime:
    return now - timedelta(days=days)


def purge_conversations(db: Session, now: datetime, days: int, *, apply: bool, commit: bool = True) -> RetentionResult:
    if days == 0:
        return RetentionResult("conversations", days, None, 0, 0, apply, skipped=True)
    cutoff = _cutoff(days, now)
    query = db.query(Triage).filter(Triage.created_at < cutoff)
    candidates = query.count()
    affected = 0
    if apply and candidates:
        affected = query.delete(synchronize_session=False)
        if commit:
            db.commit()
    return RetentionResult("conversations", days, cutoff.isoformat(), candidates, affected, apply)


def purge_intake_summaries(db: Session, now: datetime, days: int, *, apply: bool, commit: bool = True) -> RetentionResult:
    if days == 0:
        return RetentionResult("intake_summaries", days, None, 0, 0, apply, skipped=True)
    cutoff = _cutoff(days, now)
    query = (
        db.query(Visits)
        .filter(
            Visits.created_at < cutoff,
            Visits.completed_at.isnot(None),
            (Visits.symptom_summary.isnot(None)) | (Visits.ai_impression.isnot(None)),
        )
    )
    candidates = query.count()
    affected = 0
    if apply and candidates:
        affected = query.update(
            {Visits.symptom_summary: None, Visits.ai_impression: None},
            synchronize_session=False,
        )
        if commit:
            db.commit()
    return RetentionResult("intake_summaries", days, cutoff.isoformat(), candidates, affected, apply)


def purge_audit_logs(db: Session, now: datetime, days: int, *, apply: bool, commit: bool = True) -> RetentionResult:
    if days == 0:
        return RetentionResult("audit_logs", days, None, 0, 0, apply, skipped=True)
    cutoff = _cutoff(days, now)
    query = db.query(AuditLog).filter(AuditLog.created_at < cutoff)
    candidates = query.count()
    affected = 0
    if apply and candidates:
        affected = query.delete(synchronize_session=False)
        if commit:
            db.commit()
    return RetentionResult("audit_logs", days, cutoff.isoformat(), candidates, affected, apply)


def run_retention(db: Session, *, conversation_days: int | None = None, intake_summary_days: int | None = None, audit_days: int | None = None, apply: bool = False, now: datetime | None = None) -> list[RetentionResult]:
    now = now or datetime.now(timezone.utc)
    conversation_days = settings.retention_conversation_days if conversation_days is None else conversation_days
    intake_summary_days = settings.retention_intake_summary_days if intake_summary_days is None else intake_summary_days
    audit_days = settings.retention_audit_days if audit_days is None else audit_days
    if not apply:
        return [
            purge_conversations(db, now, conversation_days, apply=False),
            purge_intake_summaries(db, now, intake_summary_days, apply=False),
            purge_audit_logs(db, now, audit_days, apply=False),
        ]
    try:
        results = [
            purge_conversations(db, now, conversation_days, apply=True, commit=False),
            purge_intake_summaries(db, now, intake_summary_days, apply=True, commit=False),
            purge_audit_logs(db, now, audit_days, apply=True, commit=False),
        ]
        db.commit()
        return results
    except Exception:
        db.rollback()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply configured medical kiosk data retention")
    parser.add_argument("--apply", action="store_true", help="Actually delete/redact data (default is dry-run)")
    args = parser.parse_args(argv)

    from databases.db import SessionLocal

    db = SessionLocal()
    try:
        results = run_retention(db, apply=args.apply)
    finally:
        db.close()

    for result in results:
        print(asdict(result))
    if not args.apply:
        print("Dry run only. Re-run with --apply to apply retention.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
