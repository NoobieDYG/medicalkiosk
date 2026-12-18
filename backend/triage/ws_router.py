from config import settings

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.exceptions import HTTPException
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from databases.db import get_db
from llm.policies import external_phi_enabled
from triage.logic import process_turn
from triage.router import finalize_triage, resume_after_handoff
from triage.escalation import alert_staff
from triage.events import record_state_changes
from triage.state import state_snapshot
from triage.session import SESSION_TTL_SECONDS, SessionStoreUnavailable, create_session, delete_session, get_session, save_session
from triage.security import SessionAuthorizationError, verify_kiosk_secret
from triage.stages import TriageStage
from triage.voice import synthesize_speech, transcribe_audio

logger = logging.getLogger(__name__)

router = APIRouter(tags=["triage-ws"])


async def send_assistant_reply(
    websocket: WebSocket,
    state: dict,
    reply: str,
    doctor_options=None,
    *,
    send_confirmation_prompt: bool = True,
):
    await websocket.send_json({"type": "assistant_text", "text": reply, "stage": state["stage"]})

    if doctor_options:
        await websocket.send_json({"type": "structured_data", "kind": "doctor_list", "items": doctor_options})

    if send_confirmation_prompt and state["stage"] == TriageStage.READY_TO_FINALIZE.value:
        await websocket.send_json({"type": "awaiting_confirmation", "stage": state["stage"]})

    try:
        audio_bytes = await run_in_threadpool(synthesize_speech, reply)
        await websocket.send_bytes(audio_bytes)
    except Exception:
        logger.warning("TTS synthesis failed, continuing with text-only reply")


async def send_token(websocket: WebSocket, db: Session, session_id: str, state: dict) -> None:
    result = await run_in_threadpool(finalize_triage, db, session_id, state)
    await websocket.send_json(
        {
            "type": "token_issued",
            "token": {
                "token_number": result.token_number,
                "doctor_name": result.doctor_name,
                "department": result.department,
                "visit_id": result.visit_id,
                "slip_id": result.slip_id,
            },
        }
    )
    await websocket.close(code=1000)


async def handle_patient_turn(websocket: WebSocket, db: Session, session_id: str, state: dict, text: str) -> bool:
    resume_after_handoff(db, session_id, state)
    state["messages"].append({"role": "patient", "text": text})
    result = await run_in_threadpool(process_turn, db, state, text)
    if state["stage"] == TriageStage.STAFF_HANDOFF.value:
        alert_staff(db, session_id, state)
    state["messages"].append({"role": "assistant", "text": result.reply})
    save_session(session_id, state)

    await send_assistant_reply(
        websocket,
        state,
        result.reply,
        result.doctor_options,
        send_confirmation_prompt=not result.finalize_requested,
    )

    if not result.finalize_requested:
        return False

    try:
        await send_token(websocket, db, session_id, state)
        return True
    except HTTPException as exc:
        await websocket.send_json({"type": "error", "detail": exc.detail})
        return False


@router.websocket("/ws/kiosk/{hospital_id}/{kiosk_id}")
async def triage_ws(hospital_id: int, kiosk_id: int, websocket: WebSocket, db: Session = Depends(get_db)):
    try:
        verify_kiosk_secret(websocket.headers.get("x-kiosk-secret"))
    except SessionAuthorizationError:
        await websocket.close(code=1008, reason="Kiosk authorization failed")
        return
    if hospital_id != settings.hospital_id or (settings.require_kiosk_auth and kiosk_id != settings.kiosk_id):
        await websocket.close(code=1008, reason="Hospital scope mismatch")
        return
    origin = websocket.headers.get("origin")
    if origin is not None and origin not in settings.cors_origins:
        await websocket.close(code=1008, reason="Origin is not allowed")
        return
    await websocket.accept()

    try:
        session_id = create_session(hospital_id=hospital_id, kiosk_id=kiosk_id)
    except SessionStoreUnavailable:
        await websocket.close(code=1013, reason="Session storage unavailable")
        return
    greeting = "Hi, I'm here to help. What's bothering you today?"

    await websocket.send_json(
        {
            "type": "assistant_text", "session_id": session_id, "text": greeting,
            "stage": TriageStage.GREETING.value,
            "external_patient_data_enabled": external_phi_enabled(),
        }
    )
    try:
        await websocket.send_bytes(await run_in_threadpool(synthesize_speech, greeting))
    except Exception:
        logger.warning("TTS synthesis failed for greeting, continuing with text-only")

    try:
        while True:
            try:
                raw = await asyncio.wait_for(websocket.receive(), timeout=SESSION_TTL_SECONDS)
            except TimeoutError:
                await websocket.send_json({"type": "session_expired", "detail": "Session expired. Please reconnect."})
                await websocket.close(code=1000)
                break

            if raw["type"] == "websocket.disconnect":
                raise WebSocketDisconnect()

            state = get_session(session_id)
            if state is None:
                await websocket.send_json({"type": "session_expired", "detail": "Session expired. Please reconnect."})
                await websocket.close(code=1000)
                break

            # Binary frame: one recorded mic utterance.
            if raw.get("bytes") is not None:
                if len(raw["bytes"]) > 4 * 1024 * 1024:
                    await websocket.send_json({"type": "error", "detail": "Recording is too large."})
                    continue
                try:
                    text = await run_in_threadpool(transcribe_audio, raw["bytes"])
                except Exception:
                    await websocket.send_json({"type": "error", "detail": "Voice input is unavailable. Please type your message."})
                    continue

                if not text:
                    await websocket.send_json({"type": "error", "detail": "I did not catch that. Please try again."})
                    continue

                if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                    await websocket.send_json({"type": "error", "detail": "Please enter a message up to 2000 characters."})
                    continue
                finalized = await handle_patient_turn(websocket, db, session_id, state, text)
                if finalized:
                    break
                continue

            # Text frame: JSON control message.
            if raw.get("text") is None:
                continue

            try:
                if len(raw["text"]) > 8192:
                    raise ValueError
                payload = json.loads(raw["text"])
                if not isinstance(payload, dict):
                    raise ValueError
            except ValueError:
                await websocket.send_json({"type": "error", "detail": "Invalid message."})
                continue
            msg_type = payload.get("type")

            if msg_type == "message":
                text = payload.get("text", "")
                if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                    await websocket.send_json({"type": "error", "detail": "Please enter a message up to 2000 characters."})
                    continue
                finalized = await handle_patient_turn(websocket, db, session_id, state, text)
                if finalized:
                    break

            elif msg_type == "selection":
                if state["stage"] not in {TriageStage.AWAITING_DOCTOR_CHOICE.value, TriageStage.READY_TO_FINALIZE.value}:
                    await websocket.send_json({"type": "error", "detail": "Doctor selection is not available."})
                    continue
                doctor_id = payload.get("id")
                match = next((doctor for doctor in state["doctor_options"] if doctor.get("id") == doctor_id), None)

                if match is None:
                    await websocket.send_json(
                        {"type": "error", "detail": "That doctor is not in the current list. Please pick again."}
                    )
                    continue

                before = state_snapshot(state)
                state["selected_doctor_id"] = doctor_id
                state["stage"] = TriageStage.READY_TO_FINALIZE.value
                record_state_changes(state, before, state_snapshot(state))
                reply = f"Dr. {match['name']} is selected. Confirm to get your token."
                state["messages"].append({"role": "assistant", "text": reply})
                save_session(session_id, state)

                await send_assistant_reply(websocket, state, reply, doctor_options=None)

            elif msg_type == "end":
                try:
                    await send_token(websocket, db, session_id, state)
                except HTTPException as exc:
                    await websocket.send_json({"type": "error", "detail": exc.detail})
                    continue
                break

            else:
                await websocket.send_json({"type": "error", "detail": "Unknown message type."})

    except WebSocketDisconnect:
        logger.info("Client disconnected from triage")
    except Exception:
        logger.warning("Unexpected triage error")
        try:
            await websocket.send_json({"type": "error", "detail": "Internal server error."})
        except RuntimeError:
            pass
    finally:
        try:
            delete_session(session_id)
        except SessionStoreUnavailable:
            logger.warning("Triage session cleanup deferred to expiry")
