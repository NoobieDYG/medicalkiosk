import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str | None
    redis_url: str
    jwt_secret: str | None
    kiosk_shared_secret: str | None
    session_secret: str | None
    require_kiosk_auth: bool
    local_only_llm: bool
    cors_origins: tuple[str, ...]
    hospital_id: int
    kiosk_id: int


def load_settings() -> Settings:
    origins = tuple(item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if item.strip())
    return Settings(
        database_url=os.getenv("DATABASE_URL"),
        redis_url=os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"),
        jwt_secret=os.getenv("JWT_SECRET"),
        kiosk_shared_secret=os.getenv("KIOSK_SHARED_SECRET"),
        session_secret=os.getenv("SESSION_SECRET"),
        require_kiosk_auth=_bool("REQUIRE_KIOSK_AUTH", False),
        local_only_llm=_bool("LLM_LOCAL_ONLY", True),
        cors_origins=origins,
        hospital_id=int(os.getenv("HOSPITAL_ID", "1")),
        kiosk_id=int(os.getenv("KIOSK_ID", "1")),
    )


settings = load_settings()


def validate_startup() -> None:
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is required")
    if settings.hospital_id <= 0 or settings.kiosk_id <= 0:
        raise RuntimeError("HOSPITAL_ID and KIOSK_ID must be positive")
    if os.getenv("SESSION_STORE", "redis") not in {"redis", "memory"}:
        raise RuntimeError("SESSION_STORE must be redis or memory")
    if os.getenv("APP_ENV", "development") == "production":
        if os.getenv("SESSION_STORE", "redis") != "redis":
            raise RuntimeError("Production requires Redis sessions")
        if not all((settings.jwt_secret, settings.session_secret, settings.require_kiosk_auth)):
            raise RuntimeError("Production requires dashboard and session secrets and kiosk authentication")
    if settings.require_kiosk_auth and not settings.kiosk_shared_secret:
        raise RuntimeError("KIOSK_SHARED_SECRET is required when kiosk authentication is enabled")
