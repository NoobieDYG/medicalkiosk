import json
import os
from urllib import error, request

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
    }
    if llm_request.response_schema is not None:
        payload["format"] = llm_request.response_schema
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        f"{base_url}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    timeout = max(1, int(os.getenv("LLM_TIMEOUT_SECONDS", "10")))
    try:
        with request.urlopen(req, timeout=timeout) as response:
            decoded = json.loads(response.read().decode("utf-8"))
    except (error.URLError, TimeoutError, ValueError, OSError) as exc:
        raise LLMProviderError(f"Ollama request failed: {exc}") from exc

    text = decoded.get("response")
    if not isinstance(text, str) or not text.strip():
        raise LLMProviderError("Ollama returned an empty response")
    return LLMResponse(text=text.strip(), provider="ollama", model=model)
