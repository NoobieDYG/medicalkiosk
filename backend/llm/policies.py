import os
from urllib.parse import urlsplit

from .errors import LLMPolicyError
from .models import LLMRequest


def local_only() -> bool:
    return os.getenv("LLM_LOCAL_ONLY", "true").strip().lower() not in {"0", "false", "no", "off"}


def provider_name() -> str:
    return os.getenv("LLM_PROVIDER", "ollama").strip().lower()


LOCAL_PROVIDERS = {"ollama", "local_openai_compatible"}
EXTERNAL_PROVIDERS = {"gemini", "anthropic", "openai_compatible"}


def external_phi_enabled() -> bool:
    return not local_only() and os.getenv("LLM_ALLOW_EXTERNAL_PHI", "").lower() in {"1", "true", "yes", "on"}


def validate_provider(provider: str) -> None:
    if provider not in LOCAL_PROVIDERS | EXTERNAL_PROVIDERS:
        raise LLMPolicyError("Unsupported LLM provider")
    if local_only() and provider in EXTERNAL_PROVIDERS:
        raise LLMPolicyError(f"External provider '{provider}' is disabled in local-only mode")
    if provider in LOCAL_PROVIDERS:
        variable = "OLLAMA_BASE_URL" if provider == "ollama" else "OPENAI_COMPATIBLE_BASE_URL"
        default = "http://127.0.0.1:11434" if provider == "ollama" else ""
        endpoint = urlsplit(os.getenv(variable, default))
        allowed_hosts = {"localhost", "127.0.0.1", "::1"} | {
            host.strip().lower() for host in os.getenv("LLM_LOCAL_HOSTS", "").split(",") if host.strip()
        }
        if endpoint.scheme not in {"http", "https"} or endpoint.hostname not in allowed_hosts or endpoint.username:
            raise LLMPolicyError(f"{variable} must specify an approved hospital model host")


def validate_request(request: LLMRequest, provider: str) -> None:
    validate_provider(provider)
    if not request.user_content.strip() or len(request.user_content) > 24000:
        raise LLMPolicyError("LLM request content is outside the allowed range")
    if request.max_output_tokens < 1 or request.max_output_tokens > 4096:
        raise LLMPolicyError("LLM output token limit is outside the allowed range")
    if provider in EXTERNAL_PROVIDERS and request.contains_phi and not external_phi_enabled():
        raise LLMPolicyError("Patient content requires explicit external PHI authorization")
