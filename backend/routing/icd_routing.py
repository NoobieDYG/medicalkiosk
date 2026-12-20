import logging

from sqlalchemy.orm import Session

from databases.models import ICDCodes
from llm.errors import LLMError
from triage.embeddings import get_embedding

DEFAULT_DEPARTMENT = "General Medicine"
SIMILARITY_THRESHOLD = 0.6  # cosine distance — tune once you see real matches; lower = stricter

logger = logging.getLogger(__name__)


def map_symptom_to_department(db: Session, symptom: str, body_part: str = "", hospital_id: int | None = None):
    """Returns (department, icd_code). icd_code is None if nothing matched closely enough."""
    query_text = f"{symptom} {body_part}".strip()
    if not query_text:
        return DEFAULT_DEPARTMENT, None

    # The vector-distance operator is Postgres/pgvector-specific. Local SQLite
    # runs use the same safe default routing without pretending similarity search
    # is available.
    if db.bind.dialect.name != "postgresql":
        return DEFAULT_DEPARTMENT, None

    try:
        embedding = get_embedding(query_text)
    except LLMError as exc:
        # Local-only mode and provider outages fall back to deterministic
        # default routing instead of blocking the patient or leaking PHI.
        logger.warning("Embedding routing unavailable; using default department: %s", exc)
        return DEFAULT_DEPARTMENT, None

    query = db.query(ICDCodes, ICDCodes.embedding.cosine_distance(embedding).label("distance"))
    if hospital_id is not None:
        query = query.filter(ICDCodes.hospital_id == hospital_id)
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
