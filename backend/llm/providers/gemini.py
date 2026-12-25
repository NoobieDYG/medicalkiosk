import os
from dataclasses import dataclass

from ..errors import LLMProviderError
from ..models import LLMRequest, LLMResponse


@dataclass
class GeminiProvider:
    client: object | None = None

    def _client(self):
        from google import genai
        from google.genai import types

        if self.client is None:
            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                raise LLMProviderError("GEMINI_API_KEY is not configured")
            self.client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    timeout=max(10_000, int(os.getenv("TRIAGE_LLM_TIMEOUT_MS", "10000"))),
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        return self.client

    def complete(self, llm_request: LLMRequest) -> LLMResponse:
        from google.genai import types

        config_kwargs = {
            "system_instruction": llm_request.system_prompt,
            "max_output_tokens": llm_request.max_output_tokens,
            "temperature": 0,
            "thinking_config": types.ThinkingConfig(thinking_level="minimal"),
        }
        if llm_request.response_schema is not None:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = llm_request.response_schema

        model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        try:
            response = self._client().models.generate_content(
                model=model,
                contents=llm_request.user_content,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            text = getattr(response, "text", None)
            if not text:
                text = response.candidates[0].content.parts[0].text
        except Exception as exc:
            raise LLMProviderError(f"Gemini request failed: {exc}") from exc

        if not isinstance(text, str) or not text.strip():
            raise LLMProviderError("Gemini returned an empty response")
        return LLMResponse(text=text.strip(), provider="gemini", model=model)
