"""The order of providers, fallback, resting and the checks on every answer. All offline."""

import asyncio
from decimal import Decimal

import pytest
from pydantic import BaseModel

from app.llm.client import LlmClient, NoAnswerError
from app.llm.mock import MockProvider
from app.llm.models import estimate_cost
from app.llm.types import (
    Completion,
    Failure,
    Message,
    ProviderError,
    Request,
    Role,
    Tool,
    ToolCall,
    Usage,
)

QUESTION = [Message(Role.USER, "Find a veg biryani")]
SEARCH = Tool("search_dishes", "Search for dishes", {"type": "object", "properties": {}})


class Intent(BaseModel):
    dish: str
    budget: int


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def says(text: str) -> Message:
    return Message(Role.ASSISTANT, text)


def calls(*tool_calls: ToolCall) -> Message:
    return Message(Role.ASSISTANT, tool_calls=tool_calls)


def fails(failure: Failure, retry_after: float | None = None) -> ProviderError:
    return ProviderError("first", failure, "simulated", retry_after)


def make_client(*providers, clock=None, timeout=5) -> LlmClient:
    return LlmClient(providers, timeout, rest_seconds=30, clock=clock or Clock())


def ask(client: LlmClient, messages=QUESTION, **options):
    return asyncio.run(client.complete(messages, **options))


def test_first_provider_answers_and_the_second_is_not_asked() -> None:
    first = MockProvider(says("Hello"), name="first")
    second = MockProvider(name="second")

    reply = ask(make_client(first, second))

    assert (reply.message.content, reply.provider, reply.failures) == ("Hello", "first", ())
    assert second.requests == []


@pytest.mark.parametrize("failure", list(Failure))
def test_every_kind_of_failure_falls_back_with_the_same_request(failure: Failure) -> None:
    first = MockProvider(fails(failure), name="first")
    second = MockProvider(says("Hello"), name="second")

    reply = ask(make_client(first, second), tools=[SEARCH])

    assert reply.provider == "second"
    assert [error.failure for error in reply.failures] == [failure]
    assert first.requests == second.requests


def test_a_slow_provider_is_stopped() -> None:
    class Slow:
        name = "slow"
        model = "slow"
        finished = False

        async def complete(self, request: Request) -> Completion:
            await asyncio.sleep(5)
            self.finished = True
            return Completion(says("Too late"), self.model)

    slow = Slow()
    reply = ask(make_client(slow, MockProvider(says("Hello")), timeout=0.02))

    assert reply.message.content == "Hello"
    assert reply.failures[0].failure is Failure.TIMEOUT
    assert not slow.finished


@pytest.mark.parametrize(
    "bad",
    [
        says(""),
        says("   "),
        calls(ToolCall("1", "delete_everything", {})),
        calls(ToolCall("1", "search_dishes", {}), ToolCall("1", "search_dishes", {})),
    ],
    ids=["empty", "blank", "unknown tool", "same ID twice"],
)
def test_an_unusable_answer_falls_back(bad: Message) -> None:
    good = calls(ToolCall("2", "search_dishes", {"query": "biryani"}))

    reply = ask(
        make_client(MockProvider(bad, name="first"), MockProvider(good)), tools=[SEARCH]
    )

    # Only the good call is returned, so only that one can be run.
    assert reply.message == good
    assert reply.failures[0].failure is Failure.MALFORMED


def test_a_fallback_never_runs_a_tool_twice() -> None:
    order = Tool("place_order", "Order", {"type": "object", "properties": {}})
    # The first provider asks for the order in an unusable answer, then hits its limit.
    first = MockProvider(
        calls(ToolCall("a", "place_order", {}), ToolCall("b", "unknown", {})),
        fails(Failure.RATE_LIMITED),
        name="first",
    )
    second = MockProvider(calls(ToolCall("c", "place_order", {})), says("Ordered"), name="second")
    client = make_client(first, second)
    history, ran = list(QUESTION), []

    while (reply := ask(client, history, tools=[order])).message.tool_calls:
        history.append(reply.message)
        for call in reply.message.tool_calls:
            ran.append(call.id)
            history.append(Message(Role.TOOL, "Order 1", tool_call_id=call.id))

    assert ran == ["c"]
    # The provider that finishes the conversation has seen the result.
    assert second.requests[-1].messages == tuple(history)
    assert history[-1].content == "Order 1"


def test_structured_answer_is_parsed() -> None:
    client = make_client(MockProvider(says('{"dish": "biryani", "budget": 300}')))

    reply = ask(client, response_type=Intent)

    assert reply.parsed == Intent(dish="biryani", budget=300)


@pytest.mark.parametrize("bad", ["not JSON", '{"dish": "secret words"}', "[]"])
def test_an_answer_that_does_not_fit_the_type_falls_back_and_is_not_quoted(bad: str) -> None:
    client = make_client(MockProvider(says(bad), name="first"))

    with pytest.raises(NoAnswerError) as caught:
        ask(client, response_type=Intent)

    assert caught.value.failures[0].failure is Failure.MALFORMED
    assert bad not in str(caught.value) and "secret" not in str(caught.value)


def test_tools_and_a_response_type_together_are_refused() -> None:
    provider = MockProvider()

    with pytest.raises(ValueError):
        ask(make_client(provider), tools=[SEARCH], response_type=Intent)

    assert provider.requests == []


@pytest.mark.parametrize(("retry_after", "rest"), [(None, 30), (7.5, 7.5), (0.0, 0)])
def test_a_limited_provider_rests_and_then_returns(retry_after, rest) -> None:
    clock = Clock()
    first = MockProvider(fails(Failure.RATE_LIMITED, retry_after), name="first")
    client = make_client(first, MockProvider(name="second"), clock=clock)
    ask(client)

    if rest:
        clock.now += rest - 0.1
        assert ask(client).provider == "second"
        assert len(first.requests) == 1
        clock.now += 0.1
    assert ask(client).provider == "first"


def test_a_malformed_answer_does_not_make_a_provider_rest() -> None:
    first = MockProvider(says(""), name="first")
    client = make_client(first, MockProvider(name="second"))

    assert [ask(client).provider, ask(client).provider] == ["second", "first"]


def test_when_all_rest_the_shortest_wait_is_reported() -> None:
    first = MockProvider(fails(Failure.RATE_LIMITED, 20), name="first")
    second = MockProvider(fails(Failure.RATE_LIMITED, 4.2), name="second")
    client = make_client(first, second)

    for expected_failures in (2, 0):  # The second time, nobody is asked.
        with pytest.raises(NoAnswerError) as caught:
            ask(client)
        assert len(caught.value.failures) == expected_failures
        assert caught.value.retry_after == 5
    assert len(first.requests) == len(second.requests) == 1


def test_cost_is_estimated_only_when_price_and_usage_are_known() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=2_000_000)

    assert estimate_cost("groq", "openai/gpt-oss-120b", usage) == Decimal("1.75")
    assert estimate_cost("groq", "openai/gpt-oss-120b", None) is None
    assert estimate_cost("mock", "mock", usage) is None


def test_logs_have_the_facts_but_not_the_conversation(caplog) -> None:
    caplog.set_level("INFO")
    first = MockProvider(fails(Failure.UNAVAILABLE), name="first")

    ask(make_client(first, MockProvider(says("private answer"), name="second")))

    assert "first: unavailable" in caplog.text and "LLM answer from second" in caplog.text
    assert "biryani" not in caplog.text and "private" not in caplog.text
