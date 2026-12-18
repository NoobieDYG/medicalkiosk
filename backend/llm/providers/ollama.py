import os
import httpx

from .http_adapters import json_schema

from ..errors import LLMProviderError
from ..models import LLMRequest, LLMResponse


def complete(llm_request: LLMRequest) -> LLMResponse:
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
    payload = {
        "model": model,
        "stream": False,
        "prompt": llm_request.user_content,
        "system": llm_request.system_prompt,
        "options": {"temperature": 0, "num_predict": llm_request.max_output_tokens},
        "format": json_schema(llm_request.response_schema) if llm_request.response_schema else "",
    }
    timeout = max(1, int(os.getenv("LLM_TIMEOUT_SECONDS", "10")))
    try:
        response = httpx.post(f"{base_url}/api/generate", json=payload, timeout=timeout, trust_env=False)
        response.raise_for_status()
        decoded = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LLMProviderError("Ollama request failed") from exc
    if decoded.get("done_reason") == "length":
        raise LLMProviderError("Ollama returned an incomplete response")

    text = decoded.get("response")
    if not isinstance(text, str) or not text.strip():
        raise LLMProviderError("Ollama returned an empty response")
    return LLMResponse(text=text.strip(), provider="ollama", model=model)
