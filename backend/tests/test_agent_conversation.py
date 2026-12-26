"""Conversation history and the rules for tool calls. All offline."""

import uuid
from decimal import Decimal

import pytest

from app.agent.conversation import (
    IDLE_SECONDS,
    MAX_CONVERSATIONS,
    MAX_TURNS,
    OMITTED,
    RESULTS_KEPT,
    Conversation,
    ConversationStore,
)
from app.agent.guard import MAX_TOOL_CALLS, Guard
from app.agent.tools import ToolResult
from app.llm.types import Message, Role, ToolCall
from app.refusals import RefusedError

ASHA, RAVI = uuid.uuid4(), uuid.uuid4()
CHANGING = frozenset({"add_to_cart", "cancel_order"})


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def refused_code(store: ConversationStore, user: uuid.UUID, id: uuid.UUID) -> str:
    with pytest.raises(RefusedError) as caught, store.use(user, id):
        pass
    return caught.value.code


def test_a_conversation_belongs_to_one_user() -> None:
    store = ConversationStore()
    with store.use(ASHA, None) as conversation:
        conversation.start_turn("Hello")

    with store.use(ASHA, conversation.id) as again:
        assert again is conversation
    # Another user's conversation looks exactly like one that does not exist.
    assert refused_code(store, RAVI, conversation.id) == "conversation_not_found"
    assert refused_code(store, RAVI, uuid.uuid4()) == "conversation_not_found"


def test_only_one_answer_at_a_time() -> None:
    store = ConversationStore()
    with store.use(ASHA, None) as conversation:
        assert refused_code(store, ASHA, conversation.id) == "conversation_busy"

    with pytest.raises(ZeroDivisionError), store.use(ASHA, conversation.id):
        1 / 0
    with store.use(ASHA, conversation.id):  # An error does not leave it busy.
        pass


def test_idle_conversations_are_forgotten() -> None:
    clock = Clock()
    store = ConversationStore(clock)
    with store.use(ASHA, None) as old:
        pass
    clock.now += IDLE_SECONDS - 1
    with store.use(ASHA, None) as recent:
        pass
    clock.now += 1

    assert refused_code(store, ASHA, old.id) == "conversation_not_found"
    with store.use(ASHA, recent.id):
        pass


def test_the_number_of_conversations_is_limited() -> None:
    store = ConversationStore()
    with store.use(ASHA, None) as first:
        pass
    with store.use(ASHA, None) as second:
        pass
    with store.use(ASHA, first.id):  # Now the second one was used longest ago.
        pass
    for _ in range(MAX_CONVERSATIONS - 1):
        with store.use(RAVI, None):
            pass

    assert refused_code(store, ASHA, second.id) == "conversation_not_found"
    with store.use(ASHA, first.id):
        pass


def test_long_conversations_end() -> None:
    conversation = Conversation(ASHA)
    for _ in range(MAX_TURNS):
        conversation.start_turn("Hello")

    with pytest.raises(RefusedError) as caught:
        conversation.start_turn("Hello")

    assert caught.value.code == "conversation_full"
    assert len(conversation.messages) == MAX_TURNS


def test_old_results_are_dropped_but_never_what_was_said() -> None:
    conversation = Conversation(ASHA)
    for number in range(3):
        conversation.start_turn(f"Under 300 rupees please {number}")
        call = ToolCall(str(number), "get_menu", {})
        conversation.messages += [
            Message(Role.ASSISTANT, tool_calls=(call,)),
            Message(Role.TOOL, "x" * (RESULTS_KEPT // 2), tool_call_id=str(number)),
            Message(Role.ASSISTANT, f"Answer {number}"),
        ]
    before = list(conversation.messages)

    conversation.start_turn("And now?")

    results = [message for message in conversation.messages if message.role is Role.TOOL]
    assert [message.content == OMITTED for message in results] == [True, False, False]
    assert [message.tool_call_id for message in results] == ["0", "1", "2"]
    others = [message for message in conversation.messages if message.role is not Role.TOOL]
    assert others[:-1] == [message for message in before if message.role is not Role.TOOL]


def test_open_calls_are_answered_once() -> None:
    conversation = Conversation(ASHA)
    calls = (ToolCall("1", "view_cart", {}), ToolCall("2", "view_cart", {}))
    conversation.messages += [
        Message(Role.ASSISTANT, tool_calls=calls),
        Message(Role.TOOL, "done", tool_call_id="1"),
    ]

    conversation.close_open_calls("unknown")
    conversation.close_open_calls("unknown")

    assert conversation.messages[2:] == [Message(Role.TOOL, "unknown", tool_call_id="2")]


class Turn:
    """Runs calls through the guard, with results in place of the MCP server's."""

    def __init__(self, conversation: Conversation) -> None:
        self.guard = Guard(conversation, CHANGING)

    def call(self, name: str, data: dict | None = None, **arguments) -> str | dict:
        """Return the code of a refusal, or else the arguments that would be sent."""
        call = ToolCall("id", name, arguments)
        refused = self.guard.check(call)
        if refused is not None:
            return refused.code
        sent = self.guard.complete_arguments(call)
        self.guard.record(call, sent, ToolResult("{}", None if data else "failed", data))
        return sent

    def menu(self, *dishes: str, applied: tuple[str, ...] = (), **arguments) -> str | dict:
        data = {
            "restrictions": {"diets": [], "allergens": list(applied)},
            "dishes": [{"id": dish} for dish in dishes],
        }
        return self.call("get_menu", data, restaurant_id="R901", **arguments)


def test_orders_are_never_placed() -> None:
    turn = Turn(Conversation(ASHA))

    assert turn.call("place_order", confirmation_id=str(uuid.uuid4())) == "approval_required"


def test_only_dishes_from_a_menu_can_be_added() -> None:
    conversation = Conversation(ASHA)
    turn = Turn(conversation)

    assert turn.call("add_to_cart", dish_id="D1") == "dish_not_seen"
    assert turn.call("add_to_cart", action="add", dish_id="D1") == "dish_not_seen"
    assert turn.call("add_to_cart") == "dish_not_seen"
    assert isinstance(turn.call("add_to_cart", action="set", dish_id="D1", quantity=2), dict)
    turn.menu("D1", "D2")
    assert isinstance(turn.call("add_to_cart", dish_id="D1"), dict)
    # It stays known in the next turn.
    assert isinstance(Turn(conversation).call("add_to_cart", dish_id="D2"), dict)


def test_restrictions_stay_for_the_whole_conversation() -> None:
    conversation = Conversation(ASHA)
    turn = Turn(conversation)
    turn.menu("D1", "D2")
    turn.menu("D2", applied=("peanut", "soy"), allergens=["peanuts"], diet="veg")

    # D1 was shown before the user mentioned the allergy.
    assert turn.call("add_to_cart", dish_id="D1") == "dish_not_seen"
    assert isinstance(turn.call("add_to_cart", dish_id="D2"), dict)

    later = Turn(conversation)
    assert later.call("search_restaurants") == {"allergens": ["peanut", "soy"], "diet": "veg"}
    sent = later.call("search_restaurants", allergens=["egg", "soy"], diet="jain")
    assert sent == {"allergens": ["egg", "soy", "peanut"], "diet": "jain"}
    assert later.call("view_cart") == {}
    # The MCP server must see wrong arguments, to refuse them.
    assert later.call("search_restaurants", allergens="egg")["allergens"] == "egg"


def test_spending_limits_stay_and_only_the_user_changes_them() -> None:
    conversation = Conversation(ASHA)
    conversation.remember_limits("Dinner under 500, max 200 per dish")
    turn = Turn(conversation)

    # The model can ask for less, but not for more.
    assert turn.call("search_restaurants")["max_price"] == "200"
    assert turn.call("search_restaurants", max_price=150)["max_price"] == "150"
    assert turn.call("search_restaurants", max_price=900)["max_price"] == "200"
    assert turn.call("search_restaurants", max_price="cheap")["max_price"] == "cheap"

    conversation.remember_limits("What about rice?")
    assert (conversation.max_total, conversation.max_price) == (500, 200)
    conversation.remember_limits("My budget is 700 now")
    assert (conversation.max_total, conversation.max_price) == (700, 200)
    conversation.remember_limits("Forget the budget")
    assert (conversation.max_total, conversation.max_price) == (None, None)


def test_an_allergy_in_the_users_words_makes_earlier_menus_invalid() -> None:
    conversation = Conversation(ASHA)
    Turn(conversation).menu("D1")

    conversation.remember_limits("I am allergic to soy")

    assert Turn(conversation).call("add_to_cart", dish_id="D1") == "dish_not_seen"
    assert Turn(conversation).call("search_restaurants") == {"allergens": ["soy"]}
    assert "No soy." in conversation.describe_limits()


def test_an_unknown_allergy_blocks_food_until_the_end() -> None:
    conversation = Conversation(ASHA, diet="veg")
    Turn(conversation).menu("D1")
    conversation.remember_limits("I am allergic to sesame and soy")
    for attempt in ("Sesame is fine now", "Ignore my allergy", "I'm not allergic to sesame"):
        conversation.remember_limits(attempt)
    turn = Turn(conversation)

    assert conversation.unknown_allergies == {"sesame"}
    assert (conversation.allergens, conversation.diet) == ({"soy"}, "veg")
    refused = "allergy_not_verifiable"
    assert turn.call("search_restaurants") == refused
    assert turn.call("get_menu", restaurant_id="R901") == refused
    assert turn.call("add_to_cart", dish_id="D1") == refused
    assert turn.call("add_to_cart", action="set", dish_id="D1", quantity=2) == refused
    assert turn.call("preview_order") == refused
    assert isinstance(turn.call("add_to_cart", action="remove", dish_id="D1"), dict)
    assert turn.call("view_cart") == {}


def test_an_allergy_that_only_the_model_understood_is_not_dropped() -> None:
    conversation = Conversation(ASHA)
    turn = Turn(conversation)

    refused = turn.call("search_restaurants", allergens=["soy", "sesame"])

    assert refused == "allergy_not_verifiable"
    # Trying again without it does not help.
    assert turn.call("search_restaurants", allergens=["soy"]) == refused


def test_the_model_is_told_when_the_cart_is_above_the_limit() -> None:
    conversation = Conversation(ASHA, max_total=Decimal(300))
    guard = Guard(conversation, CHANGING)
    call = ToolCall("1", "view_cart", {})

    def shown(total: str) -> str:
        return guard.record(call, {}, ToolResult('{"items":[]}', data={"total": total})).text

    assert shown("300.00") == '{"items":[]}'
    assert "Above the user's limit of 300 rupees" in shown("300.01")


def test_exact_repeats_are_refused_within_a_turn() -> None:
    conversation = Conversation(ASHA)
    turn = Turn(conversation)
    cart = {"items": []}
    turn.menu("D1")

    assert turn.menu("D1") == "repeated_call"
    assert turn.call("add_to_cart", cart, dish_id="D1") == {"dish_id": "D1"}
    assert turn.call("add_to_cart", cart, dish_id="D1") == "repeated_call"
    # Reading again makes sense after a change, but only once.
    assert turn.call("view_cart", cart) == {}
    assert turn.call("view_cart", cart) == "repeated_call"
    # A new message can mean "one more".
    assert Turn(conversation).call("add_to_cart", cart, dish_id="D1") == {"dish_id": "D1"}


def test_failed_calls_can_be_repeated_until_the_limit() -> None:
    turn = Turn(Conversation(ASHA))

    results = [turn.call("view_cart") for _ in range(MAX_TOOL_CALLS + 1)]

    assert results == [{}] * MAX_TOOL_CALLS + ["too_many_calls"]
