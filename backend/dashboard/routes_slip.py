from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from databases.db import get_db
from databases.models import Visits
from .audit import record_audit_event
from .slip import build_slip

slip_router = APIRouter(tags=["slip"])


@slip_router.get("/slip/{slip_id}")
def get_public_slip(slip_id: str, response: Response, db: Session = Depends(get_db)):
    visit = db.query(Visits).filter(Visits.slip_id == slip_id).first()
    if visit is None:
        raise HTTPException(status_code=404, detail="Slip not found")
    record_audit_event(
        db,
        action="public_slip.viewed",
        hospital_id=visit.hospital_id,
        actor_type="public",
        resource_type="visit",
        resource_id=visit.id,
    )
    response.headers["Cache-Control"] = "no-store"
    return build_slip(db, visit)