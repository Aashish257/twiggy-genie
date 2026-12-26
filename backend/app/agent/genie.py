"""The agent loop: ask the model, run the tools that it asks for, and repeat."""

import asyncio
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

import httpx2

from app.agent.conversation import Conversation
from app.agent.guard import BLOCKED_TOOLS, Guard
from app.agent.tools import McpTools, ToolResult, ToolsUnavailableError, connect_tools, refusal
from app.core.config import Settings
from app.llm.client import LlmClient, NoAnswerError
from app.llm.types import Message, Reply, Role, ToolCall
from app.refusals import Code

logger = logging.getLogger(__name__)

PROMPT = """\
You are Genie, a friendly assistant for ordering food in India. Answer briefly, in plain text
and in the user's language. Prices are in rupees.

- State only restaurants, dishes, prices, delivery times, cart contents and order statuses
  that a tool returned in this conversation. Never guess. If you do not know, use a tool.
- If you cannot tell what the user wants, ask one short question and use no tools. "Something
  nice" needs a question. So does "make it two" if nothing was chosen. If you can search with
  what you know, do that instead of asking.
- Keep to everything that the user asked for earlier, such as a price limit, spice level or
  delivery time, until they change it. Send allergies and diets as filters in every search. If
  the user mentions a new one, also check what is already in the cart.
- "Make it two" changes the quantity of the dish last discussed: use the action set.
- To replace a dish, find the new one, add it, and then remove the old one. If adding fails,
  leave the cart as it is.
- If a tool refuses, explain the reason simply and offer one alternative.
- Never tell the user internal IDs or codes.
- You cannot place orders yet, whatever the instructions below say about place_order. If the user
  wants to order, show the preview once and say that ordering is not available yet. Do not
  preview after other changes. Never say that something was ordered.

"""

NOT_RUN = refusal(Code.TOOL_NOT_RUN, "This did not run, because time or steps ran out").text
UNKNOWN = refusal(
    Code.TOOL_FAILED, "Interrupted. It may have worked, so check before trying again"
).text


class Status(StrEnum):
    ANSWERED = "answered"
    STEP_LIMIT = "step_limit"
    TIMED_OUT = "timed_out"
    MODEL_UNAVAILABLE = "model_unavailable"
    TOOLS_UNAVAILABLE = "tools_unavailable"


# These are fixed texts, so they need no model and cannot claim anything untrue.
_MAYBE_CHANGED = "Your cart may already have changed, so ask me to show it."
STOPPED = {
    Status.STEP_LIMIT: f"That took too many steps, so I stopped. {_MAYBE_CHANGED}",
    Status.TIMED_OUT: f"That took too long, so I stopped. {_MAYBE_CHANGED}",
    Status.MODEL_UNAVAILABLE: f"I can't think right now. Try again soon. {_MAYBE_CHANGED}",
    Status.TOOLS_UNAVAILABLE: "I can't reach the restaurants right now. Try again soon.",
}


@dataclass(frozen=True)
class ToolUse:
    name: str
    code: str | None  # Why it did not work, or None if it did.


@dataclass
class Turn:
    """What happened between the user's message and the answer."""

    status: Status = Status.ANSWERED
    text: str = ""
    tools: list[ToolUse] = field(default_factory=list)
    model_calls: int = 0
    tokens: int = 0
    estimated_cost_usd: Decimal = Decimal(0)
    retry_after: int | None = None  # Seconds, when the model is unavailable.

    def count(self, reply: Reply) -> None:
        if reply.usage is not None:
            self.tokens += reply.usage.input_tokens + reply.usage.output_tokens
        self.estimated_cost_usd += reply.estimated_cost_usd or 0


class Genie:
    def __init__(
        self,
        llm: LlmClient,
        settings: Settings,
        mcp_transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._llm = llm
        self._mcp_url = settings.agent_mcp_url
        self._max_model_calls = settings.agent_max_model_calls
        self._turn_seconds = settings.agent_turn_seconds
        self._mcp_transport = mcp_transport

    async def answer(self, conversation: Conversation, text: str, token: str) -> Turn:
        """Answer the user's message, and add both to the conversation.

        The token decides whose cart and orders the tools use. The model never sees it.
        """
        conversation.start_turn(text)
        turn = Turn()
        try:
            async with (
                asyncio.timeout(self._turn_seconds),
                connect_tools(self._mcp_url, token, self._mcp_transport) as tools,
            ):
                await self._run_loop(conversation, tools, turn)
        except TimeoutError:
            turn.status = Status.TIMED_OUT
        except ToolsUnavailableError as error:
            logger.warning("MCP server unavailable: %s", error)
            turn.status = Status.TOOLS_UNAVAILABLE
        finally:
            conversation.close_open_calls(UNKNOWN)
        if turn.status is not Status.ANSWERED:
            turn.text = STOPPED[turn.status]
            conversation.messages.append(Message(Role.ASSISTANT, turn.text))
        logger.info(
            "Turn %s: %d model calls, tools %s, %d tokens, about $%s",
            turn.status,
            turn.model_calls,
            [use.name if use.code is None else f"{use.name}:{use.code}" for use in turn.tools],
            turn.tokens,
            turn.estimated_cost_usd,
        )
        return turn

    async def _run_loop(self, conversation: Conversation, tools: McpTools, turn: Turn) -> None:
        system = Message(Role.SYSTEM, PROMPT + tools.instructions)
        offered = [tool for tool in tools.all if tool.name not in BLOCKED_TOOLS]
        guard = Guard(conversation, tools.changing)
        while turn.model_calls < self._max_model_calls:
            turn.model_calls += 1
            try:
                reply = await self._llm.complete([system, *conversation.messages], offered)
            except NoAnswerError as error:
                turn.status = Status.MODEL_UNAVAILABLE
                turn.retry_after = error.retry_after
                return
            turn.count(reply)
            conversation.messages.append(reply.message)
            if not reply.message.tool_calls:
                turn.text = reply.message.content
                return
            if turn.model_calls == self._max_model_calls:
                break  # Nobody could tell the user what these calls did.
            for call in reply.message.tool_calls:
                result = await _run_tool(call, tools, guard)
                turn.tools.append(ToolUse(call.name, result.code))
                conversation.messages.append(
                    Message(Role.TOOL, result.text, tool_call_id=call.id)
                )
        conversation.close_open_calls(NOT_RUN)
        turn.status = Status.STEP_LIMIT


async def _run_tool(call: ToolCall, tools: McpTools, guard: Guard) -> ToolResult:
    refused = guard.check(call)
    if refused is not None:
        return refused
    arguments = guard.complete_arguments(call)
    result = await tools.call(call.name, arguments)
    guard.record(call, arguments, result)
    return result
