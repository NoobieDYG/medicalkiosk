import os
from urllib.parse import urlsplit

import httpx

from ..errors import LLMProviderError
from ..models import LLMRequest, LLMResponse


def json_schema(schema: dict) -> dict:
    result = {key: value for key, value in schema.items() if key != "nullable"}
    kind = schema["type"].lower()
    result["type"] = [kind, "null"] if schema.get("nullable") else kind
    if "properties" in schema:
        result["properties"] = {key: json_schema(value) for key, value in schema["properties"].items()}
        result["additionalProperties"] = False
    return result


def _post(url: str, payload: dict, headers: dict) -> dict:
    try:
        response = httpx.post(
            url, json=payload, headers=headers,
            timeout=max(1, int(os.getenv("LLM_TIMEOUT_SECONDS", "10"))),
            trust_env=False,
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LLMProviderError("Provider request failed") from exc


def complete_openai_compatible(request: LLMRequest, provider: str) -> LLMResponse:
    model = os.getenv("OPENAI_COMPATIBLE_MODEL")
    base_url = os.getenv("OPENAI_COMPATIBLE_BASE_URL")
    key = os.getenv("OPENAI_COMPATIBLE_API_KEY")
    if not model or not base_url or (provider == "openai_compatible" and not key):
        raise LLMProviderError("OpenAI-compatible provider is missing configuration")
    endpoint = urlsplit(base_url)
    if provider == "openai_compatible" and (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username):
        raise LLMProviderError("External OpenAI-compatible endpoints require HTTPS")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": request.system_prompt},
            {"role": "user", "content": request.user_content},
        ],
        "max_completion_tokens": request.max_output_tokens,
    }
    if request.response_schema:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "triage", "strict": True, "schema": json_schema(request.response_schema)},
        }
    response = _post(
        f"{base_url.rstrip('/')}/chat/completions", payload,
        {"Authorization": f"Bearer {key}"} if key else {},
    )
    try:
        choice = response["choices"][0]
        if choice["finish_reason"] == "stop":
            return _response(choice["message"]["content"], provider, model)
    except (KeyError, IndexError, TypeError):
        pass
    raise LLMProviderError("OpenAI-compatible provider returned an incomplete response")


def complete_anthropic(request: LLMRequest) -> LLMResponse:
    model = os.getenv("ANTHROPIC_MODEL")
    key = os.getenv("ANTHROPIC_API_KEY")
    if not model or not key:
        raise LLMProviderError("Anthropic provider is missing configuration")
    payload = {
        "model": model,
        "system": request.system_prompt,
        "messages": [{"role": "user", "content": request.user_content}],
        "max_tokens": request.max_output_tokens,
    }
    if request.response_schema:
        payload["output_config"] = {
            "format": {"type": "json_schema", "schema": json_schema(request.response_schema)},
        }
    response = _post(
        "https://api.anthropic.com/v1/messages", payload,
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    try:
        if response["stop_reason"] == "end_turn":
            text = "".join(block["text"] for block in response["content"] if block["type"] == "text")
            return _response(text, "anthropic", model)
    except (KeyError, TypeError):
        pass
    raise LLMProviderError("Anthropic returned an incomplete response")


def _response(text, provider: str, model: str) -> LLMResponse:
    if not isinstance(text, str) or not text.strip():
        raise LLMProviderError("Provider returned an empty response")
    return LLMResponse(text=text.strip(), provider=provider, model=model)
