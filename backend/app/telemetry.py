import logging
import time
import uuid

from fastapi import Request

logger = logging.getLogger("medicalkiosk.requests")


async def request_telemetry(request: Request, call_next):
    request_id = uuid.uuid4().hex
    started = time.monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        route = request.scope.get("route")
        logger.info(
            "request id=%s method=%s route=%s status=%s elapsed_ms=%d",
            request_id, request.method, getattr(route, "path", "unmatched"),
            status, (time.monotonic() - started) * 1000,
        )
