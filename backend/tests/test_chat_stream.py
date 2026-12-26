"""Following an answer while it is made, through POST /api/chat/stream."""

import asyncio
import json
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from types import SimpleNamespace

import httpx2
import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.agent import summaries
from app.agent.conversation import MAX_TURNS, ConversationStore
from app.agent.genie import Turn
from app.agent.turns import TurnRunner
from app.api.routes.chat import MESSAGES_PER_USER
from app.core.tokens import create_access_token
from app.llm.client import LlmClient
from app.llm.mock import MockProvider
from app.main import create_app
from app.refusals import RefusedError
from tests.support import in_parallel
from tests.test_chat import MENU, Chat, add, says

needs_catalog = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]


def read_events(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


class Listener(Chat):
    def stream(self, message: str | None = "Hello", **body) -> httpx2.Response:
        if message is not None:
            body["message"] = message
        body = {"message_id": str(uuid.uuid4()), "conversation_id": self.id} | body
        return self._api.post("/api/chat/stream", json=body, headers=self._headers)

    def events(self, message: str | None = "Hello", **body) -> list[tuple[str, dict]]:
        response = self.stream(message, **body)
        assert response.status_code == 200, response.text
        events = read_events(response.text)
        self.id = events[0][1]["conversation_id"]
        return events

    def review(self) -> dict:
        return self.events(None, action="review_order")[-1][1]

    def follow(self, message_id: str) -> httpx2.Response:
        return self._api.get(f"/api/chat/turns/{message_id}", headers=self._headers)

    def read(self, id: str | None = None) -> httpx2.Response:
        return self._api.get(f"/api/chat/{id or self.id}", headers=self._headers)


class TestStream:
    pytestmark = needs_catalog

    def test_the_steps_and_the_answer(self, api: TestClient) -> None:
        user = Listener(api, MockProvider(MENU, add("D9001"), says("Added for ₹100.")))

        events = user.events("Add rice")

        assert [name for name, _ in events] == [
            "started",
            "thinking",
            "tool_started",
            "tool_finished",
            "thinking",
            "tool_started",
            "tool_finished",
            "thinking",
            "reply",
        ]
        assert events[2][1] == {"step": 0, "tool": "get_menu"}
        assert events[3][1] == {
            "step": 0,
            "tool": "get_menu",
            "code": None,
            "detail": "Spice Corner, 7 dishes",
        }
        assert events[6][1]["detail"] == "Total ₹100.00"
        reply = events[-1][1]
        assert (reply["reply"], reply["status"]) == ("Added for ₹100.", "answered")
        assert reply["question"] is None

    def test_a_refused_step_says_so(self, api: TestClient) -> None:
        user = Listener(api, MockProvider(add("D9001"), says("Sorry")))

        [finished] = [data for name, data in user.events() if name == "tool_finished"]

        assert (finished["code"], finished["detail"]) == ("dish_not_seen", None)

    def test_the_same_message_never_runs_twice(self, api: TestClient) -> None:
        model = MockProvider(MENU, add("D9001"), says("Added."), default="Again")
        user = Listener(api, model)
        message_id = str(uuid.uuid4())

        responses = in_parallel(
            [lambda: user.stream("Add rice", message_id=message_id) for _ in range(5)]
        )
        responses += [user.stream("Add rice", message_id=message_id), user.follow(message_id)]

        assert {response.status_code for response in responses} == {200}
        assert len({json.dumps(read_events(response.text)) for response in responses}) == 1
        assert len(model.requests) == 3
        assert user.quantities() == {"D9001": 1}

    def test_an_id_cannot_be_reused_for_another_message(self, api: TestClient) -> None:
        user = Listener(api, MockProvider())
        message_id = str(uuid.uuid4())
        user.stream("One", message_id=message_id)

        response = user.stream("Two", message_id=message_id)

        assert (response.status_code, response.json()["code"]) == (409, "message_id_reused")

    def test_retries_do_not_count_as_messages(self, api: TestClient) -> None:
        user = Listener(api, MockProvider())
        message_id = str(uuid.uuid4())
        for _ in range(MESSAGES_PER_USER + 1):
            assert user.stream(message_id=message_id).status_code == 200
        for _ in range(MESSAGES_PER_USER - 1):
            assert user.stream().status_code == 200

        limited = user.stream()

        assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0

    def test_failures_after_the_start_are_events(self, api: TestClient) -> None:
        user = Listener(api, MockProvider())
        for _ in range(MAX_TURNS):
            user.events()
        assert user.events()[-1] == (
            "failed",
            {
                "code": "conversation_full",
                "detail": "This conversation is too long. Start a new one",
            },
        )

        class Broken:
            async def answer(self, *args, **options):
                raise ZeroDivisionError("private detail")

        api.app.state.genie = Broken()
        user.id = None
        name, data = user.events()[-1]
        assert (name, data["code"]) == ("failed", None) and "private" not in str(data)
        # The conversation is free again.
        user.use_models(MockProvider(says("Back")))
        assert user.events()[-1][1]["reply"] == "Back"

    def test_other_users_and_expired_sessions_see_nothing(self, api: TestClient) -> None:
        asha, ravi = Listener(api, MockProvider()), Listener(api)
        message_id = str(uuid.uuid4())
        asha.events("private", message_id=message_id)

        for response in (ravi.follow(message_id), ravi.read(asha.id), asha.read(message_id)):
            assert response.status_code == 404 and "private" not in response.text
        settings = api.app.state.settings.model_copy(update={"jwt_expiry_minutes": -1})
        asha._headers = {"Authorization": f"Bearer {create_access_token(uuid.uuid4(), settings)}"}
        for response in (asha.stream(), asha.follow(message_id), asha.read()):
            assert response.status_code == 401

    @pytest.mark.parametrize(
        "body",
        [
            {},
            {"message": "Hi", "action": "review_order"},
            {"action": "place_order"},
            {"message": "Hi", "message_id": None},
            {"message": " "},
            {"message": "Hi", "messages": []},
        ],
    )
    def test_invalid_requests(self, api: TestClient, body: dict) -> None:
        assert Listener(api, MockProvider()).stream(**({"message": None} | body)).status_code == 422


class TestReview:
    """The button that asks to order the cart, without a model."""

    pytestmark = needs_catalog

    def test_ordering_works_without_a_model(self, api: TestClient) -> None:
        model = MockProvider()
        user = Listener(api, model)
        user.add("D9004", 9)

        first = user.review()
        assert (first["awaiting"], first["model_calls"]) == ("order", 0)
        question = first["question"]
        assert question["items"][0]["line_total"] == question["total"] == "2250.00"
        assert (question["step"], question["total_steps"]) == (1, 2)
        assert question["address"] == "Evaluation address, Pune"
        # Pressing the button again only asks the first question again.
        assert user.review()["question"]["step"] == 1
        second = user.events("yes")[-1][1]
        assert second["question"]["step"] == 2 and user.orders() == []
        placed = user.events("yes")
        assert placed[1][1] == {"step": 0, "tool": "place_order"}
        assert placed[-1][1]["question"] is None
        assert [order["total"] for order in user.orders()] == ["2250.00"]
        assert model.requests == []

    def test_the_limits_of_the_conversation_apply(self, api: TestClient) -> None:
        user = Listener(api, MockProvider(default="OK"))
        user.add("D9004")
        user.events("At most 200 rupees")
        answer = user.review()
        assert answer["question"] is None
        assert "above the limit of 200 rupees" in answer["reply"]

        user.events("My budget is 900. I am allergic to soy")
        assert "Chicken Noodles" in user.review()["reply"]

        user.events("I am allergic to sesame")
        assert "cannot check for this allergy: sesame" in user.review()["reply"]
        assert user.orders() == []

    def test_an_empty_cart(self, api: TestClient) -> None:
        answer = Listener(api, MockProvider()).review()

        assert answer["question"] is None and "cart is empty" in answer["reply"]

    def test_the_confirmation_id_never_leaves_the_server(self, api: TestClient) -> None:
        user = Listener(api, MockProvider())
        user.add("D9001")

        text = user.stream(None, action="review_order").text
        user.review()

        assert "confirmation_id" not in text + user.read().text


class TestReading:
    pytestmark = needs_catalog

    def test_a_reloaded_page_gets_the_conversation_and_the_question(self, api) -> None:
        user = Listener(api, MockProvider(MENU, says("There is rice.")))
        user.add("D9001")
        user.events("What is there?")
        question = user.review()["question"]

        read = user.read().json()

        assert [(item["role"], item["text"]) for item in read["messages"][:3]] == [
            ("user", "What is there?"),
            ("assistant", "There is rice."),
            ("user", "Review my order"),
        ]
        assert (read["question"], read["running_message_id"]) == (question, None)
        user.events("no")
        assert user.read().json()["question"] is None
        assert user.read().json()["messages"][-1]["text"] == summaries.DECLINED["order"]

    def test_a_question_that_is_being_answered_is_not_shown(self, api, monkeypatch) -> None:
        user = Listener(api, MockProvider())
        user.add("D9001")
        user.review()
        running = SimpleNamespace(message_id=uuid.uuid4())
        monkeypatch.setattr(api.app.state.turns, "running_in", lambda id: running)

        read = user.read().json()

        assert read["question"] is None
        assert read["running_message_id"] == str(running.message_id)


class Gate:
    """A model that waits until the test lets it answer."""

    name = model = "gate"

    def __init__(self, *answers) -> None:
        self._mock = MockProvider(*answers)
        self.open = threading.Event()

    async def complete(self, request):
        completion = await self._mock.complete(request)
        if len(self._mock.requests) == 2:
            await asyncio.to_thread(self.open.wait, 10)
        return completion

    @property
    def calls(self) -> int:
        return len(self._mock.requests)


@pytest.fixture
def server(api: TestClient) -> Iterator[tuple[str, object]]:
    """The API on a real port. The test client would hold everything back until the end."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        address = f"http://127.0.0.1:{port}"
        settings = api.app.state.settings.model_copy(update={"agent_mcp_url": f"{address}/mcp"})
        app = create_app(settings)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        while not server.started:
            time.sleep(0.01)
        yield address, app
        server.should_exit = True
        thread.join()


class TestInterruptions:
    pytestmark = needs_catalog

    def test_steps_arrive_early_and_a_lost_connection_changes_nothing(self, api, server) -> None:
        address, app = server
        user = Listener(api)
        gate = Gate(MENU, add("D9001"), says("Added for ₹100."))
        app.state.genie._llm = LlmClient([gate], timeout_seconds=20, rest_seconds=1)
        message_id = str(uuid.uuid4())

        with httpx2.Client(base_url=address, headers=user._headers, timeout=10) as http:
            body = {"message": "Add rice", "message_id": message_id}
            seen = ""
            with http.stream("POST", "/api/chat/stream", json=body) as response:
                assert response.headers["content-type"].startswith("text/event-stream")
                for chunk in response.iter_text():
                    seen += chunk
                    if "tool_finished" in seen:
                        break  # The model has not answered yet. Now the connection is lost.
            assert "reply" not in seen
            id = read_events(seen)[0][1]["conversation_id"]
            reading = http.get(f"/api/chat/{id}").json()
            assert reading["running_message_id"] == message_id
            busy = http.post(
                "/api/chat/stream",
                json={"message": "Hi", "message_id": str(uuid.uuid4()), "conversation_id": id},
            )
            assert (busy.status_code, busy.json()["code"]) == (409, "conversation_busy")

            gate.open.set()
            events = read_events(http.get(f"/api/chat/turns/{message_id}").text)

        assert events[-1][1]["reply"] == "Added for ₹100."
        assert [name for name, _ in events].count("tool_finished") == 2
        assert gate.calls == 3 and user.quantities() == {"D9001": 1}


def test_old_turns_are_forgotten_but_never_running_ones() -> None:
    now = 0.0
    release = asyncio.Event()

    class Slow:
        async def answer(self, conversation, text, token, report, *, is_review):
            if text == "slow":
                await release.wait()
            return Turn(text=text)

    async def check() -> None:
        nonlocal now
        store = ConversationStore(clock=lambda: now)
        runner = TurnRunner(store, clock=lambda: now)
        user = uuid.uuid4()

        def start(text: str, conversation_id=None):
            return runner.start(
                Slow(),
                user_id=user,
                token="",
                text=text,
                conversation_id=conversation_id,
                message_id=uuid.uuid4(),
            )

        quick, slow = start("quick"), start("slow")
        assert (await quick.result()).text == "quick"
        now = 10_000.0
        latest = start("latest")
        await latest.result()

        assert runner.find(user, quick.message_id) is None
        assert runner.find(user, slow.message_id) is slow
        assert runner.running_in(slow.conversation_id) is slow
        await runner.stop()
        with pytest.raises(RuntimeError):
            await slow.result()
        with pytest.raises(RefusedError):
            store.get(uuid.uuid4(), latest.conversation_id)

    asyncio.run(check())
