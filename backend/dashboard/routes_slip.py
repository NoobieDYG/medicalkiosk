"""Retired patient slip link routes. Slips are printed from the doctor dashboard and handed to the patient."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from triage.protocol import API_PREFIX

slip_router = APIRouter(prefix=API_PREFIX, tags=["retired"])

_GONE = {
    "api_version": "v1",
    "detail": {"code": "gone", "message": "Slip links are no longer available. Ask the doctor for a printed slip."},
}


@slip_router.api_route("/slip", methods=["GET", "POST"])
def retired_slip_root():
    return JSONResponse(status_code=410, content=_GONE, headers={"Cache-Control": "no-store"})


@slip_router.api_route("/slip/{slip_id}", methods=["GET", "POST"])
def retired_slip(slip_id: str):
    return JSONResponse(status_code=410, content=_GONE, headers={"Cache-Control": "no-store"})
