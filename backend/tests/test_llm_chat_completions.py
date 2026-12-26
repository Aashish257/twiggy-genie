"""How requests and answers are translated. The provider's side is simulated."""

import asyncio
import json

import httpx2
import pytest
from pydantic import BaseModel

from app.llm.chat_completions import ChatCompletionsProvider
from app.llm.types import (
    Failure,
    Message,
    ProviderError,
    Request,
    Role,
    Tool,
    ToolCall,
    Usage,
)

KEY = "test-only-key"
HELLO = Request((Message(Role.USER, "Hello"),))
SIGNATURE = {"google": {"thought_signature": "signature-a"}}


class Intent(BaseModel):
    dish: str


def answer(message: dict, **more) -> httpx2.Response:
    choice = {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", **message}}
    return httpx2.Response(200, json={"model": "real-model", "choices": [choice], **more})


def tool_call(arguments, **more) -> dict:
    function = {"name": "search_dishes", "arguments": arguments}
    return {"id": "call_1", "type": "function", "function": function, **more}


def ask(respond, request: Request = HELLO, name: str = "groq"):
    """Return the completion and the HTTP request that was sent."""
    sent = []

    def handle(http_request: httpx2.Request) -> httpx2.Response:
        sent.append(http_request)
        if isinstance(respond, Exception):
            raise respond
        return respond

    async def run():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handle)) as http:
            provider = ChatCompletionsProvider(
                name, "some-model", "https://llm.test/v1", KEY, http, 500, name == "gemini"
            )
            return await provider.complete(request)

    return asyncio.run(run()), sent[0]


def failure_of(respond) -> ProviderError:
    with pytest.raises(ProviderError) as caught:
        ask(respond)
    assert KEY not in str(caught.value) and "secret" not in str(caught.value)
    return caught.value


def test_text_answer_with_usage() -> None:
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}

    completion, sent = ask(answer({"content": "Hi"}, usage=usage))

    assert completion.message == Message(Role.ASSISTANT, "Hi")
    assert (completion.model, completion.usage) == ("real-model", Usage(10, 5))
    assert str(sent.url) == "https://llm.test/v1/chat/completions"
    assert sent.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(sent.content) == {
        "model": "some-model",
        "messages": [{"role": "user", "content": "Hello"}],
        "max_completion_tokens": 500,
    }


def test_reasoning_that_is_only_in_the_total_counts_as_output() -> None:
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 40}

    assert ask(answer({"content": "Hi"}, usage=usage))[0].usage == Usage(10, 30)


@pytest.mark.parametrize("arguments", ['{"query": "dosa"}', {"query": "dosa"}])
def test_tool_call_arguments_become_a_dictionary(arguments) -> None:
    completion, _ = ask(answer({"content": None, "tool_calls": [tool_call(arguments)]}))

    (call,) = completion.message.tool_calls
    assert (call.id, call.name, call.arguments) == ("call_1", "search_dishes", {"query": "dosa"})


@pytest.mark.parametrize("arguments", ["", None, "{}"])
def test_missing_arguments_become_an_empty_dictionary(arguments) -> None:
    completion, _ = ask(answer({"tool_calls": [tool_call(arguments)]}))

    assert completion.message.tool_calls[0].arguments == {}


def test_missing_ids_are_replaced_with_different_ones() -> None:
    call = {**tool_call("{}"), "id": None}

    completion, _ = ask(answer({"tool_calls": [call, call]}))

    first, second = completion.message.tool_calls
    assert first.id and second.id and first.id != second.id


def test_tools_and_response_type_are_written() -> None:
    schema = {"type": "object", "properties": {"query": {"type": "string"}}}
    tool = Tool("search_dishes", "Search", schema)

    _, sent = ask(answer({"content": "Hi"}), Request(HELLO.messages, (tool,)))
    assert json.loads(sent.content)["tools"] == [
        {
            "type": "function",
            "function": {"name": "search_dishes", "description": "Search", "parameters": schema},
        }
    ]

    _, sent = ask(answer({"content": "Hi"}), Request(HELLO.messages, response_type=Intent))
    written = json.loads(sent.content)["response_format"]
    assert written["type"] == "json_schema"
    assert written["json_schema"] == {"name": "Intent", "schema": Intent.model_json_schema()}


@pytest.mark.parametrize(
    ("made_by", "sent_to", "expected"),
    [
        ("gemini", "gemini", SIGNATURE),
        ("gemini", "groq", None),
        ("groq", "groq", None),
        (
            "groq",
            "gemini",
            {"google": {"thought_signature": "skip_thought_signature_validator"}},
        ),
    ],
)
def test_history_moves_between_providers(made_by, sent_to, expected) -> None:
    extra = {"extra_content": SIGNATURE} if made_by == "gemini" else {}
    first = tool_call('{"query": "dosa"}', **extra)
    second = {**tool_call("{}"), "id": "call_2"}
    made, _ = ask(answer({"tool_calls": [first, second]}), name=made_by)
    history = (
        *HELLO.messages,
        made.message,
        Message(Role.TOOL, "3 dishes", tool_call_id="call_1"),
        Message(Role.TOOL, "none", tool_call_id="call_2"),
    )

    _, sent = ask(answer({"content": "Hi"}), Request(history), name=sent_to)

    _, assistant, *results = json.loads(sent.content)["messages"]
    assert [call["id"] for call in assistant["tool_calls"]] == ["call_1", "call_2"]
    assert assistant["tool_calls"][0]["function"]["arguments"] == '{"query": "dosa"}'
    assert assistant["tool_calls"][0].get("extra_content") == expected
    assert "extra_content" not in assistant["tool_calls"][1]
    assert results == [
        {"role": "tool", "content": "3 dishes", "tool_call_id": "call_1"},
        {"role": "tool", "content": "none", "tool_call_id": "call_2"},
    ]


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (429, Failure.RATE_LIMITED),
        (408, Failure.TIMEOUT),
        (498, Failure.UNAVAILABLE),
        (500, Failure.UNAVAILABLE),
        (503, Failure.UNAVAILABLE),
        (302, Failure.REJECTED),
        (400, Failure.REJECTED),
        (401, Failure.REJECTED),
        (404, Failure.REJECTED),
        (413, Failure.REJECTED),
    ],
)
def test_http_errors(status: int, failure: Failure) -> None:
    error = failure_of(httpx2.Response(status, json={"error": {"message": "secret"}}))

    assert error.failure is failure
    assert f"HTTP {status}" in str(error)


def test_tool_call_that_groq_refused_is_malformed() -> None:
    body = {"error": {"message": "Invalid tool call", "failed_generation": "secret"}}

    assert failure_of(httpx2.Response(400, json=body)).failure is Failure.MALFORMED


@pytest.mark.parametrize(
    ("header", "seconds"),
    [("12", 12), ("2.5", 2.5), ("-3", 0), ("inf", 86400), ("soon", None), (None, None)],
)
def test_retry_after(header, seconds) -> None:
    headers = {"Retry-After": header} if header else {}

    assert failure_of(httpx2.Response(429, headers=headers)).retry_after == seconds


def test_connection_failure_is_unavailable() -> None:
    assert failure_of(httpx2.ConnectError("secret")).failure is Failure.UNAVAILABLE


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(200, text="secret, not JSON"),
        httpx2.Response(200, json=[]),
        httpx2.Response(200, json={}),
        httpx2.Response(200, json={"choices": []}),
        httpx2.Response(200, json={"choices": [{"finish_reason": "stop"}]}),
        httpx2.Response(
            200, json={"choices": [{"finish_reason": "length", "message": {"content": "secret"}}]}
        ),
        answer({"content": ["secret"]}),
        answer({"tool_calls": [tool_call('{"query": "secret')]}),
        answer({"tool_calls": [tool_call('["secret"]')]}),
        answer({"tool_calls": [{"id": "call_1"}]}),
    ],
    ids=[
        "not JSON",
        "a list",
        "no choices",
        "empty choices",
        "no message",
        "cut off",
        "content is a list",
        "cut-off arguments",
        "arguments are a list",
        "no function",
    ],
)
def test_malformed_answers(response: httpx2.Response) -> None:
    assert failure_of(response).failure is Failure.MALFORMED
