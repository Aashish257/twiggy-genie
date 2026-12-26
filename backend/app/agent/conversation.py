"""What was said in each conversation. Clients send only an ID and their new message."""

import time
import uuid
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from app.llm.types import Message, Role
from app.refusals import Code, RefusedError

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
    # The dishes that a menu showed under these restrictions.
    seen_dishes: set[str] = field(default_factory=set)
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
            conversation = self._conversations.get(id)
            # The same answer for both, so that nobody can find out which IDs exist.
            if conversation is None or conversation.user_id != user_id:
                raise RefusedError(
                    Code.CONVERSATION_NOT_FOUND, "Conversation not found. Start a new one"
                )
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
