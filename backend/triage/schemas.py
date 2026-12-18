from typing import Optional

from pydantic import BaseModel, Field


class TriageStartResponse(BaseModel):
    session_id: str
    session_token: str | None = None
    external_patient_data_enabled: bool = False
    reply: str
    stage: str


class TriageMessageRequest(BaseModel):
    session_id: str = Field(min_length=36, max_length=36)
    message: str = Field(min_length=1, max_length=2000)
    session_token: str | None = None


class TriageMessageResponse(BaseModel):
    reply: str
    stage: str
    doctor_options: Optional[list] = None


class TriageEndRequest(BaseModel):
    session_id: str = Field(min_length=36, max_length=36)
    session_token: str | None = None


class TriageEndResponse(BaseModel):
    token_number: int
    doctor_name: str
    department: str
    visit_id: int
    slip_id: str | None = None
