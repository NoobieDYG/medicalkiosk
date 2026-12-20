import os

import dotenv
import httpx

from llm.errors import LLMPolicyError, LLMProviderError
from llm.policies import local_only


dotenv.load_dotenv()

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 512


def get_embedding(text: str) -> list:
    # Embeddings are patient-derived content. In local-only mode the kiosk must
    # never send them to an internet provider, so fail closed instead of
    # silently reaching out to Azure.
    if local_only():
        raise LLMPolicyError("External embedding provider is disabled in local-only mode")

    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT", "").rstrip("/")
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-01")
    deployment = os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", EMBEDDING_MODEL)

    if not endpoint or not api_key:
        raise LLMPolicyError(
            "Azure OpenAI embedding environment variables are not configured. Set "
            "AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, and optionally "
            "AZURE_OPENAI_EMBEDDING_DEPLOYMENT."
        )

    url = f"{endpoint}/openai/deployments/{deployment}/embeddings?api-version={api_version}"
    try:
        response = httpx.post(
            url,
            headers={"api-key": api_key, "Content-Type": "application/json"},
            json={"input": text, "dimensions": EMBEDDING_DIMENSIONS},
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise LLMProviderError(f"Embedding request failed: {exc}") from exc

    return response.json()["data"][0]["embedding"]
