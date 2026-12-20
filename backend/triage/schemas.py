from typing import Optional

from pydantic import BaseModel, Field

from triage.protocol import API_VERSION


class TriageStartResponse(BaseModel):
    api_version: str = API_VERSION
    session_id: str
    session_token: str | None = None
    reply: str
    stage: str


class TriageMessageRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    session_token: str | None = None


class TriageMessageResponse(BaseModel):
    api_version: str = API_VERSION
    reply: str
    stage: str
    doctor_options: Optional[list] = None
    emergency: bool = False
    staff_handoff: bool = False


class TriageEndRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    session_token: str | None = None


class TriageEndResponse(BaseModel):
    api_version: str = API_VERSION
    token_number: int
    doctor_name: str
    department: str
    visit_id: int
    slip_id: str | None = None


class SessionEndedResponse(BaseModel):
    api_version: str = API_VERSION
    session_id: str
    closed: bool = True
