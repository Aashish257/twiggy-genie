"""Builds the client from the settings."""

import httpx2

from app.core.config import Settings
from app.llm.chat_completions import ChatCompletionsProvider
from app.llm.client import LlmClient
from app.llm.mock import MockProvider
from app.llm.types import Provider


def create_llm_client(settings: Settings, http: httpx2.AsyncClient) -> LlmClient:
    """The caller closes http."""
    return LlmClient(
        create_providers(settings, http),
        timeout_seconds=settings.llm_timeout_seconds,
        rest_seconds=settings.llm_rest_seconds,
    )


def create_providers(settings: Settings, http: httpx2.AsyncClient) -> list[Provider]:
    """Return the providers in LLM_PROVIDERS, in that order."""
    return [_create_provider(name, settings, http) for name in settings.llm_providers]


def _create_provider(name: str, settings: Settings, http: httpx2.AsyncClient) -> Provider:
    if name == "mock":
        return MockProvider()
    # The addresses are fixed, so that a wrong setting cannot send a key somewhere else.
    base_url = {
        "groq": "https://api.groq.com/openai/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
        "cloudflare": "https://api.cloudflare.com/client/v4/accounts/"
        f"{settings.cloudflare_account_id}/ai/v1",
    }[name]
    key = {
        "groq": settings.groq_api_key,
        "gemini": settings.gemini_api_key,
        "cloudflare": settings.cloudflare_api_token,
    }[name]
    return ChatCompletionsProvider(
        name=name,
        model=settings.llm_model(name),
        base_url=base_url,
        api_key=key.get_secret_value(),
        http=http,
        max_output_tokens=settings.llm_max_output_tokens,
        needs_signatures=name == "gemini",
    )
