"""Runs each message once, whether or not anybody is still listening to the answer.

A turn can change the cart, so a lost connection must neither stop it halfway nor start it
again. It therefore runs as its own task and keeps what it reported. A client that comes back
with the same message ID follows the same turn from the beginning.
"""

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any

from app.agent.conversation import IDLE_SECONDS, MAX_CONVERSATIONS, ConversationStore
from app.agent.genie import Genie, Turn
from app.refusals import Code, RefusedError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Event:
    name: str
    data: dict[str, Any]


@dataclass
class RunningTurn:
    message_id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    text: str
    started_at: float
    events: list[Event] = field(default_factory=list)
    outcome: Turn | Exception | None = None  # None while it is running.
    _news: asyncio.Event = field(default_factory=asyncio.Event)

    def report(self, name: str, **data: Any) -> None:
        self.events.append(Event(name, data))
        self._wake_followers()

    def finish(self, outcome: Turn | Exception) -> None:
        self.outcome = outcome
        self._wake_followers()

    async def follow(self) -> AsyncIterator[Event]:
        """Give everything reported so far, and then the rest as it happens."""
        index = 0
        while True:
            news = self._news
            while index < len(self.events):
                yield self.events[index]
                index += 1
            if self.outcome is not None:
                return
            await news.wait()

    async def result(self) -> Turn:
        async for _ in self.follow():
            pass
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def _wake_followers(self) -> None:
        self._news.set()
        self._news = asyncio.Event()


class TurnRunner:
    """Use it only from the event loop, like the conversations."""

    def __init__(
        self, conversations: ConversationStore, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._conversations = conversations
        self._clock = clock
        # Oldest first. The user is part of the key, so nobody can follow another user's turn.
        self._turns: OrderedDict[tuple[uuid.UUID, uuid.UUID], RunningTurn] = OrderedDict()
        self._tasks: set[asyncio.Task[None]] = set()

    def find(self, user_id: uuid.UUID, message_id: uuid.UUID) -> RunningTurn | None:
        return self._turns.get((user_id, message_id))

    def running_in(self, conversation_id: uuid.UUID) -> RunningTurn | None:
        return next(
            (
                turn
                for turn in self._turns.values()
                if turn.conversation_id == conversation_id and turn.outcome is None
            ),
            None,
        )

    def start(
        self,
        genie: Genie,
        *,
        user_id: uuid.UUID,
        token: str,
        text: str,
        conversation_id: uuid.UUID | None,
        message_id: uuid.UUID,
        is_review: bool = False,
    ) -> RunningTurn:
        """Start answering a message, or return the turn that already does."""
        existing = self.find(user_id, message_id)
        if existing is not None:
            if existing.text != text:
                raise RefusedError(Code.MESSAGE_ID_REUSED, "This ID belongs to another message")
            return existing
        self._forget_old_turns()
        with ExitStack() as stack:
            conversation = stack.enter_context(self._conversations.use(user_id, conversation_id))
            in_use = stack.pop_all()  # Given back when the task ends, not now.
        turn = RunningTurn(message_id, user_id, conversation.id, text, self._clock())
        self._turns[(user_id, message_id)] = turn

        async def run() -> None:
            outcome: Turn | Exception = RuntimeError("The turn was stopped")
            try:
                with in_use:
                    outcome = await genie.answer(
                        conversation, text, token, turn.report, is_review=is_review
                    )
            except RefusedError as error:
                outcome = error
            except Exception as error:
                logger.exception("A turn failed")
                outcome = error
            finally:
                turn.finish(outcome)

        # The event loop itself keeps only weak references to tasks.
        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return turn

    async def stop(self) -> None:
        """Stop everything, when the server shuts down."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def _forget_old_turns(self) -> None:
        for key, turn in list(self._turns.items()):
            is_old = turn.started_at < self._clock() - IDLE_SECONDS
            if not is_old and len(self._turns) < MAX_CONVERSATIONS:
                return
            if turn.outcome is not None:
                del self._turns[key]
