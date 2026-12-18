import json
import logging

from .errors import LLMError, LLMProviderError
from .models import LLMRequest, LLMResponse
from .policies import provider_name, validate_request
from .providers.http_adapters import complete_anthropic, complete_openai_compatible
from .providers.gemini import GeminiProvider
from .providers.ollama import complete as complete_ollama


logger = logging.getLogger(__name__)


def _complete(request: LLMRequest) -> LLMResponse:
    provider = provider_name()
    try:
        validate_request(request, provider)
    except LLMError:
        logger.info("Model request denied provider=%s purpose=%s", provider, request.purpose)
        raise
    if provider == "ollama":
        result = complete_ollama(request)
    elif provider == "gemini":
        result = GeminiProvider().complete(request)
    elif provider == "anthropic":
        result = complete_anthropic(request)
    else:
        result = complete_openai_compatible(request, provider)
    logger.info("Model request allowed provider=%s model=%s purpose=%s", result.provider, result.model, request.purpose)
    return result


def complete_text(
    *,
    purpose: str,
    system_prompt: str,
    user_content: str,
    max_output_tokens: int,
) -> str:
    return _complete(
        LLMRequest(
            purpose=purpose,
            system_prompt=system_prompt,
            user_content=user_content,
            max_output_tokens=max_output_tokens,
        )
    ).text


def complete_structured(
    *,
    purpose: str,
    system_prompt: str,
    user_content: str,
    response_schema: dict,
    max_output_tokens: int,
) -> dict:
    text = _complete(
        LLMRequest(
            purpose=purpose,
            system_prompt=system_prompt,
            user_content=user_content,
            max_output_tokens=max_output_tokens,
            response_schema=response_schema,
        )
    ).text
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMProviderError("LLM returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise LLMProviderError("LLM structured response must be an object")
    _validate_structured(value, response_schema)
    return value



def _validate_structured(value, schema: dict) -> None:
    if value is None and schema.get("nullable"):
        return
    kind = schema.get("type", "object").lower()
    supported = {"object": dict, "string": str, "integer": int, "boolean": bool}
    if kind not in supported or type(value) is not supported[kind]:
        raise LLMProviderError("Provider response has a field with an unexpected type")
    if kind == "object" and "properties" in schema:
        properties = schema["properties"]
        if not set(schema.get("required", ())) <= value.keys() or not value.keys() <= properties.keys():
            raise LLMProviderError("Provider response does not match the expected fields")
        for field, item in value.items():
            _validate_structured(item, properties[field])
