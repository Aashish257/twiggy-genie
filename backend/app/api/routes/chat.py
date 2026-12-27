"""Talking to Genie."""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Request, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.agent.approval import Action, Pending
from app.agent.genie import Status, Turn
from app.agent.results import Results
from app.agent.turns import RunningTurn
from app.api.dependencies import (
    AccessToken,
    ClientIp,
    CurrentUser,
    RateLimiterDep,
    forbid_caching,
)
from app.core.rate_limit import Limit
from app.db.session import SessionDep
from app.llm.types import Role
from app.refusals import Code, RefusedError

# In 15 minutes. The language models have small limits that all users share.
MESSAGES_PER_USER = 60
MESSAGES_PER_IP = 600
# What the conversation shows when the user presses the button instead of writing.
REVIEW_TEXT = "Review my order"

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(forbid_caching)])


class ChatRequest(BaseModel):
    # Forbids sending a history, which could contain invented tool results.
    model_config = ConfigDict(extra="forbid")

    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]
    conversation_id: uuid.UUID | None = None  # Leave it out to start a new conversation.


class ButtonAction(StrEnum):
    REVIEW_ORDER = "review_order"


class StreamRequest(ChatRequest):
    """A message to answer, or a button that was pressed. Never both."""

    # Chosen by the client. Sending the same one again never runs the agent twice.
    message_id: uuid.UUID
    message: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
        | None
    ) = None
    action: ButtonAction | None = None

    @model_validator(mode="after")
    def _check_one_is_given(self) -> Self:
        if (self.message is None) == (self.action is None):
            raise ValueError("Send either a message or an action")
        return self


class ToolUseResponse(BaseModel):
    name: str
    code: str | None


class QuestionItem(BaseModel):
    dish_id: str
    name: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class QuestionResponse(BaseModel):
    """What a "yes" would approve, as the MCP server returned it."""

    action: Action
    restaurant: str
    items: list[QuestionItem]
    total: Decimal
    address: str
    eta_minutes: int
    step: int = 1
    total_steps: int = 1
    expires_at: datetime | None = None  # Only for orders.
    may_have_happened: bool  # An earlier "yes" got no answer.

    @classmethod
    def build(cls, pending: Pending | None) -> Self | None:
        if pending is None:
            return None
        # The confirmation ID is left out, because only Genie may use it.
        details = pending.details
        return cls(
            **{key: details[key] for key in ("items", "total", "eta_minutes")},
            **{k: details[k] for k in ("step", "total_steps", "expires_at") if k in details},
            action=pending.action,
            restaurant=details["restaurant"]["name"],
            address=details["delivery"]["address"],
            may_have_happened=pending.may_have_happened,
        )


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    status: Status
    reply: str
    awaiting: Action | None  # What a "yes" in the next message would approve.
    question: QuestionResponse | None  # The details of what is awaiting an answer.
    tools: list[ToolUseResponse]
    model_calls: int
    retry_after: int | None
    results: Results | None  # What the tools returned. Never taken from the reply.

    @classmethod
    def build(cls, conversation_id: uuid.UUID, turn: Turn) -> Self:
        return cls(
            conversation_id=conversation_id,
            status=turn.status,
            reply=turn.text,
            awaiting=turn.pending.action if turn.pending else None,
            question=QuestionResponse.build(turn.pending),
            tools=[ToolUseResponse(name=use.name, code=use.code) for use in turn.tools],
            model_calls=turn.model_calls,
            retry_after=turn.retry_after,
            results=turn.results,
        )


class SaidResponse(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    results: Results | None  # Only for answers.


class ConversationResponse(BaseModel):
    conversation_id: uuid.UUID
    messages: list[SaidResponse]
    question: QuestionResponse | None
    running_message_id: uuid.UUID | None  # Follow it with GET /api/chat/turns/{message_id}.


_ERRORS = {
    status.HTTP_404_NOT_FOUND: {"description": "Conversation not found"},
    status.HTTP_409_CONFLICT: {"description": "Conversation busy or full"},
    status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many messages"},
}


def _start(
    request: Request,
    user: CurrentUser,
    token: AccessToken,
    limiter: RateLimiterDep,
    client_ip: ClientIp,
    session: SessionDep,
    *,
    body: ChatRequest,
    message_id: uuid.UUID,
    is_review: bool = False,
) -> RunningTurn:
    # Checking the user took a database connection. Return it now, because an answer can take
    # a minute, and the tools need connections too.
    session.close()
    turns = request.app.state.turns
    if turns.find(user.id, message_id) is None:
        limiter.take(
            Limit(("chat-user", str(user.id)), MESSAGES_PER_USER),
            Limit(("chat-ip", client_ip), MESSAGES_PER_IP),
        )
    return turns.start(
        request.app.state.genie,
        user_id=user.id,
        token=token,
        text=REVIEW_TEXT if is_review else body.message,
        conversation_id=body.conversation_id,
        message_id=message_id,
        is_review=is_review,
    )


@router.post("", responses=_ERRORS)
async def chat(
    body: ChatRequest,
    request: Request,
    user: CurrentUser,
    token: AccessToken,
    session: SessionDep,
    limiter: RateLimiterDep,
    client_ip: ClientIp,
) -> ChatResponse:
    """Answer in one piece, when everything is done."""
    running = _start(
        request, user, token, limiter, client_ip, session, body=body, message_id=uuid.uuid4()
    )
    return ChatResponse.build(running.conversation_id, await running.result())


# These are dependencies, because an endpoint that streams has already sent its status code
# when it could still find out that something is wrong.
async def _started_turn(
    body: StreamRequest,
    request: Request,
    user: CurrentUser,
    token: AccessToken,
    session: SessionDep,
    limiter: RateLimiterDep,
    client_ip: ClientIp,
) -> RunningTurn:
    return _start(
        request,
        user,
        token,
        limiter,
        client_ip,
        session,
        body=body,
        message_id=body.message_id,
        is_review=body.action is ButtonAction.REVIEW_ORDER,
    )


async def _existing_turn(
    message_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> RunningTurn:
    session.close()
    turn = request.app.state.turns.find(user.id, message_id)
    if turn is None:
        raise RefusedError(Code.TURN_NOT_FOUND, "Genie does not know this message")
    return turn


async def _events(turn: RunningTurn) -> AsyncIterator[ServerSentEvent]:
    """The steps as they happen, and at the end either a reply or a failure."""
    yield ServerSentEvent(
        event="started",
        data={"conversation_id": turn.conversation_id, "message_id": turn.message_id},
    )
    async for event in turn.follow():
        yield ServerSentEvent(event=event.name, data=event.data)
    if isinstance(turn.outcome, RefusedError):
        failure = {"code": turn.outcome.code, "detail": turn.outcome.message}
        yield ServerSentEvent(event="failed", data=failure)
    elif isinstance(turn.outcome, Exception):
        failure = {"code": None, "detail": "Something went wrong while answering"}
        yield ServerSentEvent(event="failed", data=failure)
    else:
        reply = ChatResponse.build(turn.conversation_id, turn.outcome)
        yield ServerSentEvent(event="reply", data=reply)


@router.post("/stream", response_class=EventSourceResponse, responses=_ERRORS)
async def stream_chat(
    turn: Annotated[RunningTurn, Depends(_started_turn)],
) -> AsyncIterator[ServerSentEvent]:
    """Answer while showing each step. Closing the connection does not stop the answer."""
    async for event in _events(turn):
        yield event


@router.get("/turns/{message_id}", response_class=EventSourceResponse, responses=_ERRORS)
async def follow_turn(
    turn: Annotated[RunningTurn, Depends(_existing_turn)],
) -> AsyncIterator[ServerSentEvent]:
    """Follow an answer again from its beginning, after a lost connection. Starts nothing."""
    async for event in _events(turn):
        yield event


@router.get("/{conversation_id}", responses={404: _ERRORS[404]})
async def read_conversation(
    conversation_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> ConversationResponse:
    """What was said, for a page that was reloaded."""
    session.close()
    conversation = request.app.state.conversations.get(user.id, conversation_id)
    running = request.app.state.turns.running_in(conversation_id)
    return ConversationResponse(
        conversation_id=conversation_id,
        messages=[
            SaidResponse(
                role=message.role,
                text=message.content,
                results=conversation.results.get(index),
            )
            for index, message in enumerate(conversation.messages)
            if message.role in (Role.USER, Role.ASSISTANT) and not message.tool_calls
        ],
        # While Genie is working, the last question is already being answered.
        question=None if running else QuestionResponse.build(conversation.pending),
        running_message_id=running.message_id if running else None,
    )
