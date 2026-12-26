"""What the app says to a language model and gets back, in the same form for every provider."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True)
class Tool:
    """A tool that the model may ask for. The model never runs it."""

    name: str
    description: str
    parameters: dict[str, Any]  # A JSON Schema.


@dataclass(frozen=True)
class ToolCall:
    """The model's request to run a tool."""

    id: str
    name: str
    arguments: dict[str, Any]
    # Data that one provider wants back unchanged, and the name of that provider.
    extra: dict[str, Any] | None = None
    extra_from: str | None = None


@dataclass(frozen=True)
class Message:
    role: Role
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()  # Only from the assistant.
    tool_call_id: str | None = None  # Only from a tool: the call that this answers.


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int  # Includes hidden reasoning, which providers also charge for.


@dataclass(frozen=True)
class Request:
    messages: tuple[Message, ...]
    tools: tuple[Tool, ...] = ()
    response_type: type[BaseModel] | None = None


@dataclass(frozen=True)
class Completion:
    """One provider's answer."""

    message: Message
    model: str  # As reported by the provider.
    usage: Usage | None = None


@dataclass(frozen=True)
class Reply:
    """The answer that the app gets, and what it took."""

    message: Message
    parsed: BaseModel | None  # Set when the request had a response_type.
    provider: str
    model: str
    latency_ms: int  # Of the successful attempt.
    usage: Usage | None
    # What the tokens would cost on a paid plan. Free plans charge nothing.
    estimated_cost_usd: Decimal | None
    failures: tuple["ProviderError", ...]  # The attempts before this one.


class Failure(StrEnum):
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    REJECTED = "rejected"  # A wrong key or model, or a request it does not accept.
    MALFORMED = "malformed"  # It answered, but the answer cannot be used.


class ProviderError(Exception):
    """One provider failed. The message never contains keys or the conversation."""

    def __init__(
        self, provider: str, failure: Failure, detail: str, retry_after: float | None = None
    ) -> None:
        super().__init__(f"{provider}: {failure} ({detail})")
        self.provider = provider
        self.failure = failure
        self.retry_after = retry_after  # In seconds.


class Provider(Protocol):
    """Anything that can answer a request. Raises ProviderError when it cannot."""

    name: str
    model: str

    async def complete(self, request: Request) -> Completion: ...
