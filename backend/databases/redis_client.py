import os

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry


def _redis_url() -> str:
    return os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")


# Fail fast when a local Redis service is absent. The triage session layer
# provides a development fallback instead of letting a patient request hang.
def make_redis_client(url: str | None = None, *, decode_responses: bool = True) -> redis.Redis:
    return redis.Redis.from_url(
        url or _redis_url(),
        decode_responses=decode_responses,
        socket_connect_timeout=1,
        socket_timeout=1,
        retry=Retry(NoBackoff(), 0),
        retry_on_error=[],
    )


redis_client = make_redis_client()
