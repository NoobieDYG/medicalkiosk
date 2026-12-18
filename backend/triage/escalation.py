from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from databases.models import StaffEscalation

EMERGENCY_MESSAGE = "The kiosk cannot assess emergencies. Please alert a nearby hospital staff member immediately."


def get_escalation(db: Session, session_id: str, hospital_id: int):
    return db.query(StaffEscalation).filter_by(session_id=session_id, hospital_id=hospital_id).first()


def alert_staff(db: Session, session_id: str, state: dict) -> None:
    if get_escalation(db, session_id, state["hospital_id"]) is None:
        try:
            with db.begin_nested():
                db.add(StaffEscalation(
                    session_id=session_id, hospital_id=state["hospital_id"], kiosk_id=state.get("kiosk_id"),
                ))
        except IntegrityError:
            if get_escalation(db, session_id, state["hospital_id"]) is None:
                raise
        db.commit()
