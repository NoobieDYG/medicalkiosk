"""Authenticated staff WebSocket for live queue updates."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from dashboard.auth import (
    KNOWN_ROLES,
    ROLE_DOCTOR,
    authenticate_access_token,
)
from dashboard.queue_bus import QueueSubscription
from databases.db import get_db
from triage.protocol import API_PREFIX, API_VERSION, envelope
from triage.security import SessionAuthorizationError, verify_ws_origin

logger = logging.getLogger(__name__)

router = APIRouter(tags=["doctor-queue-ws"])
AUTH_TIMEOUT_SECONDS = 5


def event_visible_to(doctor, event: dict) -> bool:
    if event.get("hospital_id") != doctor.hospital_id:
        return False
    role = getattr(doctor, "role", None) or ROLE_DOCTOR
    if role == ROLE_DOCTOR and event.get("doctor_id") not in (None, doctor.id):
        return False
    return True


async def _close(websocket: WebSocket, reason: str) -> None:
    try:
        await websocket.close(code=1008, reason=reason)
    except RuntimeError:
        pass


@router.websocket(f"{API_PREFIX}/doctor/ws/queue")
async def staff_queue_ws(websocket: WebSocket, db: Session = Depends(get_db)):
    try:
        verify_ws_origin(websocket.headers.get("origin"))
    except SessionAuthorizationError:
        await _close(websocket, "WebSocket origin is not allowed")
        return

    await websocket.accept()
    try:
        raw = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SECONDS)
    except Exception:
        await _close(websocket, "Authentication required")
        return

    if not isinstance(raw, dict) or raw.get("type") != "auth":
        await _close(websocket, "Authentication required")
        return
    version = raw.get("api_version")
    if version not in (None, API_VERSION):
        await websocket.send_json(envelope("error", detail="Unsupported protocol version.", code="unsupported_version"))
        await _close(websocket, "Unsupported protocol version")
        return

    doctor = authenticate_access_token(str(raw.get("access_token") or ""), db)
    if doctor is None:
        await websocket.send_json(envelope("error", detail="Not authenticated", code="unauthorized"))
        await _close(websocket, "Not authenticated")
        return

    role = getattr(doctor, "role", None) or ROLE_DOCTOR
    if role not in KNOWN_ROLES:
        await _close(websocket, "Insufficient role permissions")
        return

    subscription = QueueSubscription()
    subscription.start()
    await websocket.send_json(
        envelope("queue.ready", hospital_id=doctor.hospital_id, role=role)
    )

    disconnect = asyncio.Event()

    async def watch_client() -> None:
        try:
            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    break
        except WebSocketDisconnect:
            pass
        finally:
            disconnect.set()

    reader = asyncio.create_task(watch_client())
    try:
        while not disconnect.is_set():
            event_task = asyncio.create_task(subscription.get())
            stop_task = asyncio.create_task(disconnect.wait())
            done, pending = await asyncio.wait(
                {event_task, stop_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            if stop_task in done:
                break
            event = event_task.result()
            if event_visible_to(doctor, event):
                payload = {
                    key: value
                    for key, value in event.items()
                    if key not in {"event_id", "type"}
                }
                await websocket.send_json(
                    envelope("queue.updated", reason=event.get("type"), **payload)
                )
    except WebSocketDisconnect:
        logger.info("Staff queue socket closed for doctor %s", doctor.id)
    except Exception:
        logger.exception("Staff queue socket failed")
        try:
            await websocket.send_json(envelope("error", detail="Queue updates interrupted."))
        except Exception:
            pass
    finally:
        disconnect.set()
        reader.cancel()
        subscription.close()
