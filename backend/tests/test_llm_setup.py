"""The client that the settings describe, and the smoke test. The providers are simulated."""

import asyncio
import json

import httpx2
import pytest

from app.core.config import Settings
from app.llm.setup import create_llm_client, create_providers
from app.llm.smoke import check_providers
from app.llm.types import Message, Role

ACCOUNT = "0123456789abcdef" * 2
SETTINGS = Settings(
    _env_file=None,
    llm_providers=["groq", "gemini", "cloudflare"],
    groq_api_key="groq-key",
    groq_model="openai/gpt-oss-120b",
    gemini_api_key="gemini-key",
    gemini_model="gemini-3.5-flash-lite",
    cloudflare_api_token="cloudflare-key",
    cloudflare_account_id=ACCOUNT,
    cloudflare_model="@cf/google/gemma-4-26b-a4b-it",
)


def test_each_provider_gets_its_own_address_key_and_model() -> None:
    sent = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        model = json.loads(request.content)["model"]
        sent.append((str(request.url), request.headers["Authorization"], model))
        if len(sent) < 3:
            return httpx2.Response(429, headers={"Retry-After": "9"})
        usage = {"prompt_tokens": 1000, "completion_tokens": 1000}
        body = {"choices": [{"message": {"content": "Hello"}}], "usage": usage}
        return httpx2.Response(200, json=body)

    async def run():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handle)) as http:
            client = create_llm_client(SETTINGS, http)
            return await client.complete([Message(Role.USER, "Hello")])

    reply = asyncio.run(run())

    assert sent == [
        (
            "https://api.groq.com/openai/v1/chat/completions",
            "Bearer groq-key",
            "openai/gpt-oss-120b",
        ),
        (
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            "Bearer gemini-key",
            "gemini-3.5-flash-lite",
        ),
        (
            f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/v1/chat/completions",
            "Bearer cloudflare-key",
            "@cf/google/gemma-4-26b-a4b-it",
        ),
    ]
    assert reply.provider == "cloudflare"
    assert str(reply.estimated_cost_usd) == "0.0004"
    assert [error.retry_after for error in reply.failures] == [9, 9]


@pytest.mark.parametrize("works", [True, False])
def test_smoke_test_reports_what_happened(works: bool, capsys) -> None:
    sent = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        sent.append(body)
        if not works:
            return httpx2.Response(401)
        if "response_format" in body:
            message = {"content": '{"dish": "dosa", "budget": 150}'}
        elif body["messages"][-1]["role"] == "tool":
            message = {"content": "Veg Biryani"}
        else:
            function = {"name": "search_dishes", "arguments": '{"query": "biryani"}'}
            message = {"tool_calls": [{"id": "call_1", "function": function}]}
        return httpx2.Response(200, json={"choices": [{"message": message}]})

    async def run() -> bool:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handle)) as http:
            return await check_providers(create_providers(SETTINGS, http), 5)

    assert asyncio.run(run()) is works

    output = capsys.readouterr().out
    assert output.count(" OK, ") == (11 if works else 0)
    assert output.count("FAILED") == (0 if works else 3)
    assert len(sent) == (11 if works else 3)
    assert "-key" not in output
