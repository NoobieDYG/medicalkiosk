from config import settings

from sqlalchemy import func
from sqlalchemy.orm import Session
import httpx

from llm.policies import external_phi_enabled

from databases.models import ICDCodes
from triage.embeddings import get_embedding

DEFAULT_DEPARTMENT = "General Medicine"
SIMILARITY_THRESHOLD = 0.6  # cosine distance — tune once you see real matches; lower = stricter


def map_symptom_to_department(db: Session, symptom: str, body_part: str = "", hospital_id: int | None = None):
    """Returns (department, icd_code). icd_code is None if nothing matched closely enough."""
    query_text = f"{symptom or ''} {body_part or ''}".strip()
    if not query_text:
        return DEFAULT_DEPARTMENT, None

    # The vector-distance operator is Postgres/pgvector-specific. Local SQLite
    # runs use the same safe default routing without pretending similarity search
    # is available.
    if db.bind.dialect.name != "postgresql":
        return DEFAULT_DEPARTMENT, None

    if not external_phi_enabled():
        hospital_id = hospital_id if hospital_id is not None else settings.hospital_id
        # Use only exact matches against the hospital's configured routing data.
        # An ambiguous or unmatched report stays in the general intake route.
        answers = (
            db.query(ICDCodes.department, ICDCodes.code)
            .filter(
                ICDCodes.hospital_id == hospital_id,
                func.lower(ICDCodes.description).in_({query_text.lower(), (symptom or "").strip().lower()}),
            )
            .distinct().limit(2).all()
        )
        return tuple(answers[0]) if len(answers) == 1 else (DEFAULT_DEPARTMENT, None)

    try:
        embedding = get_embedding(query_text)
    except (RuntimeError, httpx.HTTPError, ValueError, KeyError):
        return DEFAULT_DEPARTMENT, None
    query = db.query(ICDCodes, ICDCodes.embedding.cosine_distance(embedding).label("distance")).filter(ICDCodes.embedding.is_not(None))
    query = query.filter(ICDCodes.hospital_id == (hospital_id if hospital_id is not None else settings.hospital_id))
    result = (
        query
        .order_by("distance")
        .first()
    )
    if result is None:
        return DEFAULT_DEPARTMENT, None

    icd_row, distance = result
    if distance > SIMILARITY_THRESHOLD:
        return DEFAULT_DEPARTMENT, None
    return icd_row.department, icd_row.code
