import base64
import hashlib
import hmac
import json
import os
import time


class SessionAuthorizationError(ValueError):
    pass


def _secret() -> bytes:
    secret = os.getenv("SESSION_SECRET")
    if not secret:
        raise SessionAuthorizationError("SESSION_SECRET is required for session authorization")
    return secret.encode("utf-8")


def create_session_token(session_id: str, hospital_id: int | None, kiosk_id: int | None) -> str:
    payload = {"sid": session_id, "hospital_id": hospital_id, "kiosk_id": kiosk_id, "exp": int(time.time()) + 1800}
    encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(_secret(), encoded.encode(), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def verify_session_token(token: str, session_id: str, hospital_id: int | None = None, kiosk_id: int | None = None) -> dict:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(_secret(), encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise SessionAuthorizationError("Invalid session signature")
        payload = json.loads(base64.urlsafe_b64decode(encoded + "===").decode())
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SessionAuthorizationError("Invalid session token") from exc

    if payload.get("sid") != session_id or int(payload.get("exp", 0)) < int(time.time()):
        raise SessionAuthorizationError("Expired or mismatched session token")
    if hospital_id is not None and payload.get("hospital_id") != hospital_id:
        raise SessionAuthorizationError("Session hospital mismatch")
    if kiosk_id is not None and payload.get("kiosk_id") != kiosk_id:
        raise SessionAuthorizationError("Session kiosk mismatch")
    return payload


def verify_ws_origin(origin: str | None) -> None:
    """Reject browser WebSocket handshakes from origins outside CORS_ORIGINS.

    Non-browser clients that omit Origin are still subject to kiosk/session
    authorization, which is checked separately.
    """
    if not origin:
        return
    from config import settings

    allowed = {item.rstrip("/") for item in settings.cors_origins}
    if origin.rstrip("/") not in allowed:
        raise SessionAuthorizationError("WebSocket origin is not allowed")


def verify_kiosk_secret(provided: str | None) -> None:
    expected = os.getenv("KIOSK_SHARED_SECRET")
    if not expected:
        if os.getenv("REQUIRE_KIOSK_AUTH", "false").lower() in {"1", "true", "yes", "on"}:
            raise SessionAuthorizationError("KIOSK_SHARED_SECRET is not configured")
        return
    if not provided or not hmac.compare_digest(provided, expected):
        raise SessionAuthorizationError("Invalid kiosk credentials")
