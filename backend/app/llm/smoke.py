"""Checks every provider in LLM_PROVIDERS with a few real, small requests.

    .venv/bin/python -m app.llm.smoke

It uses 3 requests for each provider, and 1 more for each provider after the first.
Everything in them is made up. No tool is run.
"""

import asyncio
import sys
from collections.abc import Sequence

import httpx2
from pydantic import BaseModel

from app.core.config import get_settings
from app.llm.client import LlmClient, NoAnswerError
from app.llm.setup import create_providers
from app.llm.types import Message, Provider, Reply, Role, Tool

SEARCH = Tool(
    name="search_dishes",
    description="Search for dishes by name. Always use this to find dishes.",
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Words in the dish name"}},
        "required": ["query"],
    },
)
QUESTION = Message(Role.USER, "Which biryani can I order? Search first, then answer briefly.")
RESULT = '{"dishes": [{"name": "Veg Biryani", "price": 220}]}'


class Intent(BaseModel):
    """What the user wants to eat."""

    dish: str
    budget: int


async def check_providers(providers: Sequence[Provider], timeout_seconds: float) -> bool:
    """Print the result of every check. Return whether all of them passed."""
    all_passed = True
    earlier: list[Message] | None = None  # A provider's tool call, for the next provider.
    for provider in providers:
        if provider.name == "mock":
            print("mock: skipped, because it is not a real model")
            continue
        # One provider at a time, so that no other can answer in its place.
        client = LlmClient([provider], timeout_seconds, rest_seconds=0)
        try:
            history = await _check_tool_call(client)
            await _check_answer(client, "own tool result", history)
            if earlier is not None:
                await _check_answer(client, "another provider's tool call", earlier)
            await _check_structured(client)
            earlier = history
        except (NoAnswerError, ValueError) as error:
            print(f"{provider.name}: FAILED: {error}")
            all_passed = False
    return all_passed


async def _check_tool_call(client: LlmClient) -> list[Message]:
    reply = await client.complete([QUESTION], tools=[SEARCH])
    if not reply.message.tool_calls:
        raise ValueError("it did not ask for the tool")
    _show("tool call", reply)
    results = [
        Message(Role.TOOL, RESULT, tool_call_id=call.id) for call in reply.message.tool_calls
    ]
    return [QUESTION, reply.message, *results]


async def _check_answer(client: LlmClient, check: str, history: list[Message]) -> None:
    _show(check, await client.complete(history, tools=[SEARCH]))


async def _check_structured(client: LlmClient) -> None:
    question = Message(Role.USER, "I want a dosa for at most 150 rupees. Answer in JSON.")
    reply = await client.complete([question], response_type=Intent)
    if reply.parsed.budget != 150:
        raise ValueError("the structured answer has the wrong budget")
    _show("structured answer", reply)


def _show(check: str, reply: Reply) -> None:
    print(
        f"{reply.provider}: {check} OK, {reply.model}, {reply.latency_ms} ms, "
        f"{reply.usage}, about ${reply.estimated_cost_usd}"
    )


async def main() -> int:
    settings = get_settings()
    async with httpx2.AsyncClient() as http:
        providers = create_providers(settings, http)
        passed = await check_providers(providers, settings.llm_timeout_seconds)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
