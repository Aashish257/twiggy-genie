"""Talking to Genie."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.agent.approval import Action
from app.agent.genie import Status
from app.api.dependencies import (
    AccessToken,
    ClientIp,
    CurrentUser,
    RateLimiterDep,
    forbid_caching,
)
from app.core.rate_limit import Limit
from app.db.session import SessionDep

# In 15 minutes. The language models have small limits that all users share.
MESSAGES_PER_USER = 60
MESSAGES_PER_IP = 600

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(forbid_caching)])


class ChatRequest(BaseModel):
    # Forbids sending a history, which could contain invented tool results.
    model_config = ConfigDict(extra="forbid")

    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]
    conversation_id: uuid.UUID | None = None  # Leave it out to start a new conversation.


class ToolUseResponse(BaseModel):
    name: str
    code: str | None


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    status: Status
    reply: str
    awaiting: Action | None  # What a "yes" in the next message would approve.
    tools: list[ToolUseResponse]
    model_calls: int
    retry_after: int | None


@router.post(
    "",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "Conversation not found"},
        status.HTTP_409_CONFLICT: {"description": "Conversation busy or full"},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many messages"},
    },
)
async def chat(
    body: ChatRequest,
    request: Request,
    user: CurrentUser,
    token: AccessToken,
    session: SessionDep,
    limiter: RateLimiterDep,
    client_ip: ClientIp,
) -> ChatResponse:
    # Checking the user took a database connection. Return it now, because an answer can take
    # a minute, and the tools need connections too.
    session.close()
    limiter.take(
        Limit(("chat-user", str(user.id)), MESSAGES_PER_USER),
        Limit(("chat-ip", client_ip), MESSAGES_PER_IP),
    )
    with request.app.state.conversations.use(user.id, body.conversation_id) as conversation:
        turn = await request.app.state.genie.answer(conversation, body.message, token)
    return ChatResponse(
        conversation_id=conversation.id,
        status=turn.status,
        reply=turn.text,
        awaiting=conversation.pending.action if conversation.pending else None,
        tools=[ToolUseResponse(name=use.name, code=use.code) for use in turn.tools],
        model_calls=turn.model_calls,
        retry_after=turn.retry_after,
    )
