"""The offline provider."""

import asyncio

import pytest

from app.llm.mock import MockProvider
from app.llm.types import Failure, Message, ProviderError, Request, Role

HELLO = Request((Message(Role.USER, "Hello"),))


def test_gives_prepared_answers_in_order_and_then_the_default() -> None:
    provider = MockProvider(Message(Role.ASSISTANT, "One"), default="Default")

    answers = [asyncio.run(provider.complete(HELLO)).message.content for _ in range(3)]

    assert answers == ["One", "Default", "Default"]
    assert provider.requests == [HELLO, HELLO, HELLO]


def test_raises_a_prepared_error() -> None:
    error = ProviderError("mock", Failure.RATE_LIMITED, "HTTP 429", retry_after=5)

    with pytest.raises(ProviderError) as caught:
        asyncio.run(MockProvider(error).complete(HELLO))

    assert caught.value.retry_after == 5
    assert str(caught.value) == "mock: rate_limited (HTTP 429)"
