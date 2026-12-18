from config import settings

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from databases.db import get_db
from databases.models import Queue, Visits

slip_router = APIRouter(tags=["slip"])


@slip_router.get("/slip/{slip_id}")
def get_public_slip(slip_id: str, response: Response, db: Session = Depends(get_db)):
    visit = db.query(Visits).filter(Visits.slip_id == slip_id, Visits.hospital_id == settings.hospital_id).first()
    if visit is None:
        raise HTTPException(status_code=404, detail="Slip not found")
    response.headers["Cache-Control"] = "no-store"
    queue = db.query(Queue).filter_by(visit_id=visit.id, hospital_id=visit.hospital_id).first()
    return {"token_number": queue.token_number if queue else None, "status": "completed" if visit.completed_at else "open"}