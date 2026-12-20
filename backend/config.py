import os
from dataclasses import dataclass

LOCAL_LLM_PROVIDERS = frozenset({"ollama"})
SUPPORTED_LLM_PROVIDERS = frozenset({"ollama", "gemini"})


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _non_negative_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a non-negative integer, got {raw!r}") from exc
    if value < 0:
        raise ConfigurationError(f"{name} must be a non-negative integer, got {raw!r}")
    return value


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
    llm_provider: str
    retention_conversation_days: int = 365
    retention_intake_summary_days: int = 365
    retention_audit_days: int = 365
    jwt_expiry_minutes: int = 60
    login_max_attempts: int = 5
    login_lockout_seconds: int = 900
    refresh_token_expiry_days: int = 14
    login_redis_limit: bool = True
    piper_model_sha256: str | None = None
    whisper_model_size: str = "base"


class ConfigurationError(RuntimeError):
    """Raised when required installation configuration is missing or unsafe."""


def load_settings() -> Settings:
    origins = tuple(item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if item.strip())
    raw_hospital_id = os.getenv("HOSPITAL_ID", "1")
    try:
        hospital_id = int(raw_hospital_id)
    except ValueError as exc:
        raise ConfigurationError(f"HOSPITAL_ID must be a positive integer, got {raw_hospital_id!r}") from exc
    return Settings(
        database_url=os.getenv("DATABASE_URL"),
        redis_url=os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"),
        jwt_secret=os.getenv("JWT_SECRET") or os.getenv("SESSION_SECRET"),
        kiosk_shared_secret=os.getenv("KIOSK_SHARED_SECRET"),
        session_secret=os.getenv("SESSION_SECRET") or None,
        require_kiosk_auth=_bool("REQUIRE_KIOSK_AUTH", False),
        local_only_llm=_bool("LLM_LOCAL_ONLY", True),
        cors_origins=origins,
        hospital_id=hospital_id,
        llm_provider=os.getenv("LLM_PROVIDER", "ollama").strip().lower(),
        retention_conversation_days=_non_negative_int("RETENTION_CONVERSATION_DAYS", 365),
        retention_intake_summary_days=_non_negative_int("RETENTION_INTAKE_SUMMARY_DAYS", 365),
        retention_audit_days=_non_negative_int("RETENTION_AUDIT_DAYS", 365),
        jwt_expiry_minutes=_non_negative_int("JWT_EXPIRY_MINUTES", 60),
        login_max_attempts=_non_negative_int("LOGIN_MAX_ATTEMPTS", 5),
        login_lockout_seconds=_non_negative_int("LOGIN_LOCKOUT_SECONDS", 900),
        refresh_token_expiry_days=_non_negative_int("REFRESH_TOKEN_EXPIRY_DAYS", 14),
        login_redis_limit=_bool("LOGIN_REDIS_LIMIT", True),
        piper_model_sha256=os.getenv("PIPER_MODEL_SHA256") or None,
        whisper_model_size=os.getenv("WHISPER_MODEL_SIZE", "base").strip() or "base",
    )


settings = load_settings()


def validate_settings(current: Settings | None = None) -> Settings:
    """Validate installation settings before serving traffic.

    Raises ConfigurationError listing every problem so a misconfigured
    hospital deployment fails closed at startup instead of mid-intake.
    """
    current = current or load_settings()
    problems: list[str] = []

    if not current.database_url:
        problems.append("DATABASE_URL is required")
    if not current.redis_url:
        problems.append("REDIS_URL is required")
    if current.hospital_id < 1:
        problems.append("HOSPITAL_ID must be a positive integer")
    if current.retention_conversation_days < 0:
        problems.append("RETENTION_CONVERSATION_DAYS must be zero or a positive integer")
    if current.retention_intake_summary_days < 0:
        problems.append("RETENTION_INTAKE_SUMMARY_DAYS must be zero or a positive integer")
    if current.retention_audit_days < 0:
        problems.append("RETENTION_AUDIT_DAYS must be zero or a positive integer")
    if current.jwt_expiry_minutes < 1:
        problems.append("JWT_EXPIRY_MINUTES must be a positive integer")
    if current.login_max_attempts < 1:
        problems.append("LOGIN_MAX_ATTEMPTS must be a positive integer")
    if current.login_lockout_seconds < 1:
        problems.append("LOGIN_LOCKOUT_SECONDS must be a positive integer")
    if current.refresh_token_expiry_days < 1:
        problems.append("REFRESH_TOKEN_EXPIRY_DAYS must be a positive integer")
    if current.piper_model_sha256 is not None and len(current.piper_model_sha256) != 64:
        problems.append("PIPER_MODEL_SHA256 must be a 64-character hex digest when configured")
    if not current.whisper_model_size:
        problems.append("WHISPER_MODEL_SIZE must not be empty")
    if not current.cors_origins:
        problems.append("CORS_ORIGINS must contain at least one origin")
    if not current.jwt_secret:
        problems.append("JWT_SECRET is required for doctor dashboard authentication")
    elif len(current.jwt_secret) < 32:
        problems.append("JWT_SECRET must be at least 32 characters")
    if current.session_secret is not None and len(current.session_secret) < 32:
        problems.append("SESSION_SECRET must be at least 32 characters when configured")
    if current.require_kiosk_auth and not current.kiosk_shared_secret:
        problems.append("KIOSK_SHARED_SECRET is required when REQUIRE_KIOSK_AUTH is enabled")

    if current.llm_provider not in SUPPORTED_LLM_PROVIDERS:
        problems.append(
            f"LLM_PROVIDER '{current.llm_provider}' is not supported; "
            f"choose one of {sorted(SUPPORTED_LLM_PROVIDERS)}"
        )
    if current.local_only_llm and current.llm_provider not in LOCAL_LLM_PROVIDERS:
        problems.append(
            f"LLM_PROVIDER '{current.llm_provider}' is external and is disabled when LLM_LOCAL_ONLY is enabled"
        )

    if problems:
        raise ConfigurationError("Invalid configuration: " + "; ".join(problems))
    return current
