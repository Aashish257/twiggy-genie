"""What was said in each conversation. Clients send only an ID and their new message."""

import time
import uuid
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import TYPE_CHECKING

from app.agent.approval import Pending
from app.agent.language import asks_for_language, detect_language
from app.agent.limits import read_limits
from app.agent.wishes import Topic, read_wishes, without_times
from app.llm.types import Message, Role
from app.refusals import Code, RefusedError

if TYPE_CHECKING:
    from app.agent.results import Results

MAX_TURNS = 30
IDLE_SECONDS = 2 * 60 * 60
MAX_CONVERSATIONS = 1000
# How much of the earlier tool results is kept, in characters. About 4 are one token.
RESULTS_KEPT = 8000
OMITTED = '{"omitted":"Call the tool again if you need this result"}'


@dataclass
class Conversation:
    user_id: uuid.UUID
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    messages: list[Message] = field(default_factory=list)
    # Restrictions that the user mentioned here, in addition to the profile.
    allergens: set[str] = field(default_factory=set)
    diet: str | None = None
    # What the menus do not record, such as sesame. While there is any, no food is offered.
    unknown_allergies: set[str] = field(default_factory=set)
    # Spending limits that the user stated here, in rupees.
    max_total: Decimal | None = None
    max_price: Decimal | None = None
    # The longest delivery time and the spice levels that the user accepts.
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    # How many portions the user asked for. It is open until a dish was added that often, so
    # that it also applies to a substitute.
    quantity: int | None = None
    is_quantity_open: bool = False
    has_added: bool = False
    # What the user was asked to make clear with the last answer.
    asked: Topic | None = None
    # The budget for one order in the profile, as the last search returned it. The services
    # enforce it. This is only for the model.
    budget: str | None = None
    # What the user writes in. None if that is unclear, so that the model decides.
    language: str | None = None
    has_chosen_language: bool = False  # Such as "answer in Hindi", which the model follows.
    # The dishes that a menu showed under these restrictions.
    seen_dishes: set[str] = field(default_factory=set)
    # What the user's next message can approve.
    pending: Pending | None = None
    # What the user was shown with an answer, by its position in the messages. Not for the model.
    results: dict[int, "Results"] = field(default_factory=dict)
    is_busy: bool = False
    last_used: float = 0

    def start_turn(self, text: str) -> None:
        turns = sum(message.role is Role.USER for message in self.messages)
        if turns >= MAX_TURNS:
            raise RefusedError(
                Code.CONVERSATION_FULL, "This conversation is too long. Start a new one"
            )
        self._forget_old_results()
        self.messages.append(Message(Role.USER, text))

    def remember_language(self, text: str) -> None:
        """Follow the user to another language. A short "2 naan" says nothing about it."""
        self.has_chosen_language |= asks_for_language(text)
        language = detect_language(text)
        if self.has_chosen_language:
            self.language = None
        elif language is not None or len(text.split()) > 3:
            self.language = language

    def remember_limits(self, text: str) -> None:
        """Apply the limits and allergies in a message from the user."""
        self._remember_wishes(text)
        stated = read_limits(without_times(text))
        if stated.removes_limits:
            self.max_total = self.max_price = None
        self.max_total = stated.max_total or self.max_total
        self.max_price = stated.max_price or self.max_price
        self.unknown_allergies |= stated.unknown_allergies
        if not stated.allergens <= self.allergens:
            self.allergens |= stated.allergens
            self.seen_dishes.clear()  # They were shown under weaker restrictions.

    def _remember_wishes(self, text: str) -> None:
        """Only clear words of the user change these. The model cannot."""
        wishes = read_wishes(text, self.asked)
        self.asked = wishes.unclear
        before = (self.max_eta_minutes, self.min_spice, self.max_spice)
        if wishes.forgets_time:
            self.max_eta_minutes = None
        self.max_eta_minutes = wishes.max_eta_minutes or self.max_eta_minutes
        if wishes.forgets_spice or (wishes.min_spice, wishes.max_spice) != (None, None):
            self.min_spice, self.max_spice = wishes.min_spice, wishes.max_spice
        if before != (self.max_eta_minutes, self.min_spice, self.max_spice):
            self.seen_dishes.clear()  # They were shown under other limits.
        if wishes.quantity is not None:
            self.quantity = wishes.quantity
            # "Make it 3" sets the quantity of a dish that is in the cart, if there is one.
            self.is_quantity_open = not (wishes.is_new_total and self.has_added)
        elif wishes.is_other_quantity:
            self.quantity, self.is_quantity_open = None, False
        elif wishes.is_substitution and self.quantity is not None:
            self.is_quantity_open = True

    def describe_limits(self) -> str:
        """For the model, so that it does not suggest what the code would refuse."""
        limits = []
        if self.max_total is not None:
            limits.append(f"- The whole order costs at most {self.max_total} rupees.")
        if self.max_price is not None:
            limits.append(f"- One dish costs at most {self.max_price} rupees.")
        if self.max_eta_minutes is not None:
            limits.append(f"- Delivery takes at most {self.max_eta_minutes} minutes.")
        if self.min_spice is not None:
            limits.append(f"- Spice level {self.min_spice} or more.")
        if self.max_spice is not None:
            limits.append(f"- Spice level {self.max_spice} or less.")
        if self.allergens:
            limits.append(f"- No {', '.join(sorted(self.allergens))}.")
        if self.diet:
            limits.append(f"- Diet: {self.diet}.")
        text = ""
        if self.language is not None:
            text += f"The user writes in {self.language}. Answer in the same language.\n"
        if self.budget is not None:
            text += (
                f"The user's profile has a budget of {self.budget} rupees for a whole order, and"
                " code enforces it. Compare it with the quantity times the price before you"
                " suggest or add anything. If the user wants more than it allows, say so at once."
                " Only they can change it, in their profile.\n"
            )
        if limits:
            text += "The user set these limits in this conversation, and code enforces them:\n"
            text += "\n".join(limits) + "\n"
            text += (
                "They hold until the user changes them in clear words. If nothing fits, say so,"
                " and ask whether to change one. Never change one yourself.\n"
            )
        if self.is_quantity_open:
            text += (
                f"The user wants {self.quantity} portions. Code adds that many, also of another"
                " dish. If that is not possible, say why and ask how many they want instead.\n"
            )
        if self.unknown_allergies:
            text += (
                "The user has an allergy that the menus do not record, so no dish can be"
                " checked. Do not recommend, add or order food, and never call a dish safe. You"
                " can still show the cart, remove dishes, and track or cancel an order.\n"
            )
        return text

    def keep_results(self, results: "Results") -> None:
        """Remember what was shown with the last answer, for a page that is reloaded."""
        for index in reversed(range(len(self.messages))):
            message = self.messages[index]
            if message.role is Role.ASSISTANT and not message.tool_calls:
                self.results[index] = results
                return

    def close_open_calls(self, result: str) -> None:
        """Answer the tool calls that were never answered. Models refuse a history with any."""
        answered = {message.tool_call_id for message in self.messages}
        open_calls = [
            call.id
            for message in self.messages
            for call in message.tool_calls
            if call.id not in answered
        ]
        self.messages += [Message(Role.TOOL, result, tool_call_id=id) for id in open_calls]

    def _forget_old_results(self) -> None:
        """Drop the oldest tool results. What the user and Genie said is always kept."""
        kept = 0
        for index in reversed(range(len(self.messages))):
            message = self.messages[index]
            if message.role is Role.TOOL:
                kept += len(message.content)
                if kept > RESULTS_KEPT:
                    self.messages[index] = replace(message, content=OMITTED)


class ConversationStore:
    """Keeps conversations in memory, so they are lost on restart.

    Use it only from the event loop. Nothing in it waits, so requests cannot interfere.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        # The one that was used longest ago comes first.
        self._conversations: OrderedDict[uuid.UUID, Conversation] = OrderedDict()

    def get(self, user_id: uuid.UUID, id: uuid.UUID) -> Conversation:
        """Return the user's conversation for reading, also while it is being answered."""
        conversation = self._conversations.get(id)
        # The same answer for both, so that nobody can find out which IDs exist.
        if conversation is None or conversation.user_id != user_id:
            raise RefusedError(
                Code.CONVERSATION_NOT_FOUND, "Conversation not found. Start a new one"
            )
        return conversation

    @contextmanager
    def use(self, user_id: uuid.UUID, id: uuid.UUID | None) -> Iterator[Conversation]:
        """Give one request the user's conversation, or a new one if there is no ID."""
        self._forget_idle_ones()
        if id is None:
            if len(self._conversations) >= MAX_CONVERSATIONS:
                self._conversations.popitem(last=False)
            conversation = Conversation(user_id)
            self._conversations[conversation.id] = conversation
        else:
            conversation = self.get(user_id, id)
            if conversation.is_busy:
                raise RefusedError(
                    Code.CONVERSATION_BUSY, "Genie is still answering your last message"
                )
        conversation.is_busy = True
        self._touch(conversation)
        try:
            yield conversation
        finally:
            conversation.is_busy = False
            self._touch(conversation)

    def _touch(self, conversation: Conversation) -> None:
        conversation.last_used = self._clock()
        if conversation.id in self._conversations:
            self._conversations.move_to_end(conversation.id)

    def _forget_idle_ones(self) -> None:
        while self._conversations:
            oldest = next(iter(self._conversations.values()))
            if oldest.last_used > self._clock() - IDLE_SECONDS:
                return
            del self._conversations[oldest.id]
