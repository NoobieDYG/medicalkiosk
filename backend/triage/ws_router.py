import json
import logging

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.exceptions import HTTPException
from sqlalchemy.orm import Session

from config import settings
from databases.db import get_db
from triage.logic import process_turn
from triage.protocol import (
    API_PREFIX,
    API_VERSION,
    EVENT_ASSISTANT_TEXT,
    EVENT_AWAITING_CONFIRMATION,
    EVENT_EMERGENCY_ESCALATION,
    EVENT_ERROR,
    EVENT_STRUCTURED_DATA,
    EVENT_TOKEN_ISSUED,
    emergency_payload,
    envelope,
)
from triage.router import finalize_triage
from triage.session import create_session, delete_session, get_session, save_session
from triage.security import SessionAuthorizationError, verify_kiosk_secret, verify_ws_origin
from triage.stages import TriageStage
from triage.voice import synthesize_speech, transcribe_audio

logger = logging.getLogger(__name__)

WS_PREFIX = f"{API_PREFIX}/triage"
router = APIRouter(tags=["triage-ws"])


async def send_assistant_reply(
    websocket: WebSocket,
    state: dict,
    reply: str,
    doctor_options=None,
    *,
    send_confirmation_prompt: bool = True,
):
    await websocket.send_json(
        envelope(EVENT_ASSISTANT_TEXT, text=reply, stage=state["stage"])
    )

    if state["stage"] == TriageStage.EMERGENCY_ESCALATION.value:
        await websocket.send_json(emergency_payload(state["stage"]))
        return

    if doctor_options:
        await websocket.send_json(
            envelope(EVENT_STRUCTURED_DATA, kind="doctor_list", items=doctor_options)
        )

    if send_confirmation_prompt and state["stage"] == TriageStage.READY_TO_FINALIZE.value:
        await websocket.send_json(envelope(EVENT_AWAITING_CONFIRMATION, stage=state["stage"]))

    try:
        audio_bytes = synthesize_speech(reply)
        await websocket.send_bytes(audio_bytes)
    except Exception:
        logger.exception("TTS synthesis failed, continuing with text-only reply")


async def send_token(websocket: WebSocket, db: Session, session_id: str, state: dict) -> None:
    result = finalize_triage(db, session_id, state)
    await websocket.send_json(
        envelope(
            EVENT_TOKEN_ISSUED,
            token={
                "token_number": result.token_number,
                "doctor_name": result.doctor_name,
                "department": result.department,
                "visit_id": result.visit_id,
                "slip_id": result.slip_id,
            },
        )
    )


async def handle_patient_turn(websocket: WebSocket, db: Session, session_id: str, state: dict, text: str) -> bool:
    state["messages"].append({"role": "patient", "text": text})
    result = process_turn(db, state, text)
    state["messages"].append({"role": "assistant", "text": result.reply})
    save_session(session_id, state)

    await send_assistant_reply(
        websocket,
        state,
        result.reply,
        result.doctor_options,
        send_confirmation_prompt=not result.finalize_requested,
    )

    if state["stage"] == TriageStage.EMERGENCY_ESCALATION.value:
        return False

    if not result.finalize_requested:
        return False

    try:
        await send_token(websocket, db, session_id, state)
        return True
    except HTTPException as exc:
        await websocket.send_json(envelope(EVENT_ERROR, detail=exc.detail))
        return False


async def _run_session(websocket: WebSocket, db: Session, hospital_id: int, kiosk_id: int) -> None:
    session_id = create_session(hospital_id=hospital_id, kiosk_id=kiosk_id)
    greeting = "Hi, I'm here to help. What's bothering you today?"

    await websocket.send_json(
        envelope(
            EVENT_ASSISTANT_TEXT,
            session_id=session_id,
            text=greeting,
            stage=TriageStage.GREETING.value,
        )
    )
    try:
        await websocket.send_bytes(synthesize_speech(greeting))
    except Exception:
        logger.exception("TTS synthesis failed for greeting, continuing with text-only")

    try:
        while True:
            raw = await websocket.receive()

            if raw["type"] == "websocket.disconnect":
                raise WebSocketDisconnect()

            state = get_session(session_id)
            if state is None:
                await websocket.send_json(
                    envelope(EVENT_ERROR, detail="Session expired. Please reconnect.", code="session_expired")
                )
                break

            # Binary frame: one recorded mic utterance.
            if raw.get("bytes") is not None:
                try:
                    text = transcribe_audio(raw["bytes"])
                except Exception:
                    logger.exception("Speech transcription failed")
                    await websocket.send_json(
                        envelope(EVENT_ERROR, detail="I could not process that audio. Please type your answer or try again.")
                    )
                    continue

                if not text:
                    await websocket.send_json(
                        envelope(EVENT_ERROR, detail="I did not catch that. Please try again.")
                    )
                    continue

                finalized = await handle_patient_turn(websocket, db, session_id, state, text)
                if finalized:
                    break
                continue

            # Text frame: JSON control message.
            if raw.get("text") is None:
                continue

            try:
                payload = json.loads(raw["text"])
            except json.JSONDecodeError:
                await websocket.send_json(envelope(EVENT_ERROR, detail="Malformed message."))
                continue

            if not isinstance(payload, dict):
                await websocket.send_json(envelope(EVENT_ERROR, detail="Malformed message."))
                continue

            if payload.get("api_version") not in (None, API_VERSION):
                await websocket.send_json(
                    envelope(EVENT_ERROR, detail="Unsupported protocol version.", code="unsupported_version")
                )
                continue

            msg_type = payload.get("type")

            if msg_type == "message":
                text = str(payload.get("text", "")).strip()
                if not text:
                    await websocket.send_json(envelope(EVENT_ERROR, detail="Please enter a message."))
                    continue
                if len(text) > 2000:
                    await websocket.send_json(
                        envelope(EVENT_ERROR, detail="That message is too long. Please shorten it.")
                    )
                    continue
                finalized = await handle_patient_turn(websocket, db, session_id, state, text)
                if finalized:
                    break

            elif msg_type == "selection":
                doctor_id = payload.get("id")
                match = next((doctor for doctor in state["doctor_options"] if doctor.get("id") == doctor_id), None)

                if match is None:
                    await websocket.send_json(
                        envelope(EVENT_ERROR, detail="That doctor is not in the current list. Please pick again.")
                    )
                    continue

                state["selected_doctor_id"] = doctor_id
                state["stage"] = TriageStage.READY_TO_FINALIZE.value
                reply = f"Great - you are booked with Dr. {match.get('name', 'the selected doctor')}. Confirm to get your token."
                state["messages"].append({"role": "assistant", "text": reply})
                save_session(session_id, state)

                await send_assistant_reply(websocket, state, reply, doctor_options=None)

            elif msg_type == "end":
                try:
                    await send_token(websocket, db, session_id, state)
                except HTTPException as exc:
                    await websocket.send_json(envelope(EVENT_ERROR, detail=exc.detail))
                    continue
                break

            else:
                await websocket.send_json(envelope(EVENT_ERROR, detail=f"Unknown message type: {msg_type}"))

    except WebSocketDisconnect:
        logger.info("Client disconnected from triage session %s", session_id)
        delete_session(session_id)
    except Exception:
        logger.exception("Unexpected error in triage session %s", session_id)
        delete_session(session_id)
        try:
            await websocket.send_json(envelope(EVENT_ERROR, detail="Internal server error."))
        except RuntimeError:
            pass


async def _accept_and_run(websocket: WebSocket, hospital_id: int, kiosk_id: int, db: Session) -> None:
    if hospital_id != settings.hospital_id:
        await websocket.close(code=1008, reason="Unknown hospital installation")
        return
    try:
        verify_ws_origin(websocket.headers.get("origin"))
    except SessionAuthorizationError:
        await websocket.close(code=1008, reason="WebSocket origin is not allowed")
        return
    try:
        verify_kiosk_secret(websocket.headers.get("x-kiosk-secret"))
    except SessionAuthorizationError:
        await websocket.close(code=1008, reason="Kiosk authorization failed")
        return
    await websocket.accept()
    await _run_session(websocket, db, hospital_id, kiosk_id)


@router.websocket(f"{WS_PREFIX}/ws/kiosk/{{hospital_id}}/{{kiosk_id}}")
async def triage_ws(hospital_id: int, kiosk_id: int, websocket: WebSocket, db: Session = Depends(get_db)):
    await _accept_and_run(websocket, hospital_id, kiosk_id, db)
