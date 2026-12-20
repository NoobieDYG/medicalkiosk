"""Model inventory, checksum verification, and sanitized config export helpers."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from config import Settings, load_settings

PIPER_MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "en_US-lessac-medium.onnx"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_model_manifest(current: Settings | None = None) -> dict[str, Any]:
    current = current or load_settings()
    piper_files: dict[str, Any] = {}
    for suffix in ("", ".json"):
        path = Path(f"{PIPER_MODEL_PATH}{suffix}")
        piper_files[path.name] = {
            "present": path.exists(),
            "sha256": sha256_file(path) if path.exists() else None,
        }
    configured = getattr(current, "piper_model_sha256", None)
    actual = piper_files.get(PIPER_MODEL_PATH.name, {}).get("sha256")
    return {
        "llm": {
            "provider": current.llm_provider,
            "local_only": current.local_only_llm,
            "ollama_model": os.getenv("OLLAMA_MODEL", "llama3.2:3b"),
            "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        },
        "speech": {
            "whisper_model_size": getattr(current, "whisper_model_size", None)
            or os.getenv("WHISPER_MODEL_SIZE", "base"),
            "piper_files": piper_files,
            "piper_checksum_configured": bool(configured),
            "piper_checksum_matches": (configured == actual) if configured else None,
        },
    }


def verify_model_checksums(current: Settings | None = None) -> None:
    """Fail startup when a pinned local speech model checksum does not match."""
    current = current or load_settings()
    configured = getattr(current, "piper_model_sha256", None)
    if not configured:
        return
    if not PIPER_MODEL_PATH.exists():
        raise RuntimeError("PIPER_MODEL_PATH is missing but PIPER_MODEL_SHA256 is configured")
    actual = sha256_file(PIPER_MODEL_PATH)
    if actual.lower() != configured.lower():
        raise RuntimeError(
            "PIPER_MODEL_SHA256 does not match the installed Piper model; refusing to start"
        )


def _safe_url(value: str | None) -> dict[str, Any] | None:
    if not value:
        return None
    parts = urlsplit(value)
    # Never include userinfo (which may contain passwords) in exported config.
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    netloc = f"{host}{port}"
    return {
        "scheme": parts.scheme,
        "host": netloc,
        "database": parts.path.lstrip("/") or None,
        "query_present": bool(parts.query),
    }


def export_config(current: Settings | None = None) -> dict[str, Any]:
    """Administrative configuration export without secrets or patient data."""
    current = current or load_settings()
    return {
        "installation": {
            "hospital_id": current.hospital_id,
            "api_version": "v1",
            "cors_origins": list(current.cors_origins),
        },
        "policy": {
            "local_only_llm": current.local_only_llm,
            "llm_provider": current.llm_provider,
            "require_kiosk_auth": current.require_kiosk_auth,
            "sql_echo": os.getenv("SQL_ECHO", "false").strip().lower() in {"1", "true", "yes", "on"},
        },
        "connections": {
            "database": _safe_url(current.database_url),
            "redis": _safe_url(current.redis_url),
        },
        "secrets_configured": {
            "jwt_secret": bool(current.jwt_secret),
            "session_secret": bool(current.session_secret),
            "kiosk_shared_secret": bool(current.kiosk_shared_secret),
            "gemini_api_key": bool(os.getenv("GEMINI_API_KEY")),
            "azure_openai_api_key": bool(os.getenv("AZURE_OPENAI_API_KEY")),
        },
        "auth": {
            "jwt_expiry_minutes": current.jwt_expiry_minutes,
            "refresh_token_expiry_days": getattr(current, "refresh_token_expiry_days", 14),
            "login_max_attempts": current.login_max_attempts,
            "login_lockout_seconds": current.login_lockout_seconds,
            "login_redis_limit": getattr(current, "login_redis_limit", True),
        },
        "retention_days": {
            "conversations": current.retention_conversation_days,
            "intake_summaries": current.retention_intake_summary_days,
            "audit_logs": current.retention_audit_days,
        },
        "models": build_model_manifest(current),
    }


def main() -> int:
    print(json.dumps(export_config(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
