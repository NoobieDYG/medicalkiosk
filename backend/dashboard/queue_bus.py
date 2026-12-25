"""Hospital queue fan-out for staff dashboards.

Publishes small events after token issuance and visit completion. Redis
pub/sub is used when available so multiple API workers can deliver the same
event. Subscribers on this worker also receive in-process delivery so a
single-worker deployment still updates live if Redis is unavailable.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import threading
from typing import Any

from databases.redis_client import make_pubsub_client, make_redis_client

logger = logging.getLogger(__name__)

CHANNEL = "medkiosk:queue"
ALLOWED_EVENT_TYPES = frozenset({"token.issued", "visit.completed"})

_local_subscribers: list["QueueSubscription"] = []
_local_lock = threading.Lock()


def _sanitize_event(event: dict[str, Any]) -> dict[str, Any] | None:
    event_type = event.get("type")
    if event_type not in ALLOWED_EVENT_TYPES:
        return None
    try:
        hospital_id = int(event["hospital_id"])
        visit_id = int(event["visit_id"])
    except (KeyError, TypeError, ValueError):
        return None
    payload: dict[str, Any] = {
        "type": event_type,
        "hospital_id": hospital_id,
        "visit_id": visit_id,
        "event_id": str(event.get("event_id") or secrets.token_hex(8)),
    }
    if event.get("doctor_id") is not None:
        try:
            payload["doctor_id"] = int(event["doctor_id"])
        except (TypeError, ValueError):
            return None
    if event.get("token_number") is not None:
        try:
            payload["token_number"] = int(event["token_number"])
        except (TypeError, ValueError):
            return None
    return payload


def _fanout_local(payload: dict[str, Any]) -> None:
    with _local_lock:
        subscribers = list(_local_subscribers)
    for subscription in subscribers:
        subscription.enqueue(payload)


def publish_queue_event(event: dict[str, Any]) -> None:
    payload = _sanitize_event(event)
    if payload is None:
        logger.warning("Ignoring malformed queue event")
        return

    try:
        client = make_redis_client()
        client.publish(CHANNEL, json.dumps(payload))
    except Exception:
        logger.warning("Redis unavailable for queue fan-out; using in-process delivery")

    _fanout_local(payload)


class QueueSubscription:
    def __init__(self) -> None:
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._closed = False
        self._thread: threading.Thread | None = None
        self._pubsub = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._seen: set[str] = set()

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        with _local_lock:
            _local_subscribers.append(self)
        try:
            make_redis_client().ping()
            client = make_pubsub_client()
            pubsub = client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(CHANNEL)
            self._pubsub = pubsub
            self._thread = threading.Thread(target=self._listen_redis, name="queue-bus", daemon=True)
            self._thread.start()
        except Exception:
            logger.warning("Redis unavailable for queue subscription; using in-process delivery")

    def _listen_redis(self) -> None:
        pubsub = self._pubsub
        loop = self._loop
        if pubsub is None or loop is None:
            return
        while not self._closed:
            try:
                message = pubsub.get_message(timeout=1.0)
            except Exception:
                logger.warning("Queue Redis subscription interrupted")
                break
            if not message or message.get("type") != "message":
                continue
            try:
                payload = json.loads(message.get("data") or "")
            except (TypeError, json.JSONDecodeError):
                continue
            sanitized = _sanitize_event(payload if isinstance(payload, dict) else {})
            if sanitized is None:
                continue
            self.enqueue(sanitized)

    def enqueue(self, payload: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or self._closed:
            return

        def _put() -> None:
            try:
                self._queue.put_nowait(payload)
            except asyncio.QueueFull:
                logger.warning("Dropping queue event for a slow staff subscriber")

        try:
            loop.call_soon_threadsafe(_put)
        except RuntimeError:
            logger.warning("Queue subscriber loop is closed")

    async def get(self) -> dict[str, Any]:
        while True:
            event = await self._queue.get()
            event_id = str(event.get("event_id") or "")
            if event_id and event_id in self._seen:
                continue
            if event_id:
                self._seen.add(event_id)
                if len(self._seen) > 500:
                    self._seen = set(list(self._seen)[-250:])
            return event

    def close(self) -> None:
        self._closed = True
        with _local_lock:
            if self in _local_subscribers:
                _local_subscribers.remove(self)
        if self._pubsub is not None:
            try:
                self._pubsub.close()
            except Exception:
                pass
            self._pubsub = None


def reset_queue_bus() -> None:
    with _local_lock:
        _local_subscribers.clear()
