"""The agent loop, with a simulated model and the real MCP server and database."""

import uuid

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.agent.conversation import Conversation
from app.agent.genie import Genie, Turn
from app.llm.client import LlmClient
from app.llm.mock import MockProvider
from app.llm.types import Message, Role, ToolCall
from tests.support import Assistant

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]


def uses(name: str, **arguments) -> Message:
    return Message(Role.ASSISTANT, tool_calls=(ToolCall(uuid.uuid4().hex, name, arguments),))


def answer(api: TestClient, model: MockProvider, user: Assistant, transport=None) -> Turn:
    llm = LlmClient([model], timeout_seconds=5, rest_seconds=30)
    genie = Genie(llm, api.app.state.settings, transport or httpx2.ASGITransport(api.app))
    conversation = Conversation(uuid.uuid4())
    return api.portal.call(genie.answer, conversation, "I want noodles", user.token)


def test_the_loop_runs_tools_until_the_model_answers(api: TestClient) -> None:
    model = MockProvider(
        uses("get_menu", restaurant_id="R901"),
        uses("add_to_cart", dish_id="D9004"),
        Message(Role.ASSISTANT, "I added Chicken Noodles for ₹250."),
    )
    user = Assistant(api)

    turn = answer(api, model, user)

    assert (turn.status, turn.text) == ("answered", "I added Chicken Noodles for ₹250.")
    assert [use.name for use in turn.tools] == ["get_menu", "add_to_cart"]
    assert user.quantities() == {"D9004": 1}
    # Each call gets everything so far: rules and message, then two more for every tool.
    assert [len(request.messages) for request in model.requests] == [2, 4, 6]


def test_a_text_answer_ends_the_loop_at_once(api: TestClient) -> None:
    model = MockProvider(Message(Role.ASSISTANT, "Which noodles would you like?"))

    turn = answer(api, model, Assistant(api))

    assert (turn.text, turn.model_calls) == ("Which noodles would you like?", 1)
    assert turn.tools == []


def test_without_tools_the_model_is_not_asked(api: TestClient) -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    model = MockProvider()

    turn = answer(api, model, Assistant(api), httpx2.MockTransport(fail))

    assert (turn.status, turn.model_calls) == ("tools_unavailable", 0)
    assert "can't reach the restaurants" in turn.text
