"""Asks the providers in order until one gives a usable answer.

It never runs tools. An answer is checked completely before it is returned, so a tool call
from a failed attempt never reaches the code that runs tools.
"""

import asyncio
import logging
import math
import time
from collections.abc import Callable, Sequence

from pydantic import BaseModel, ValidationError

from app.llm.models import estimate_cost
from app.llm.types import (
    Completion,
    Failure,
    Message,
    Provider,
    ProviderError,
    Reply,
    Request,
    Tool,
)

logger = logging.getLogger(__name__)

# Failures that are likely to happen again if the same provider is asked right away.
_NEEDS_REST = {Failure.RATE_LIMITED, Failure.TIMEOUT, Failure.UNAVAILABLE}


EMPTY = "the answer is empty"


class NoAnswerError(Exception):
    """Every provider failed or is resting."""

    @property
    def is_empty(self) -> bool:
        """Whether a model answered, but with nothing."""
        return any(EMPTY in str(failure) for failure in self.failures)

    def __init__(self, failures: tuple[ProviderError, ...], retry_after: int | None) -> None:
        super().__init__("; ".join(map(str, failures)) or "Every provider is resting")
        self.failures = failures
        self.retry_after = retry_after  # Seconds until a resting provider can be asked.


class LlmClient:
    def __init__(
        self,
        providers: Sequence[Provider],
        timeout_seconds: float,
        rest_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._providers = tuple(providers)
        self._timeout = timeout_seconds
        self._rest = rest_seconds
        self._clock = clock
        self._resting_until: dict[str, float] = {}

    async def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[Tool] = (),
        response_type: type[BaseModel] | None = None,
    ) -> Reply:
        """Return the first usable answer, or raise NoAnswerError.

        Pass the whole conversation every time. Nothing is remembered between calls.
        """
        if tools and response_type is not None:
            raise ValueError("Groq does not support tools and a response_type together")
        request = Request(tuple(messages), tuple(tools), response_type)
        failures: list[ProviderError] = []
        for provider in self._providers:
            if self._clock() < self._resting_until.get(provider.name, 0):
                continue
            started = self._clock()
            try:
                completion, parsed = await self._ask(provider, request)
            except ProviderError as error:
                logger.warning("LLM attempt failed: %s, model %s", error, provider.model)
                failures.append(error)
                if error.failure in _NEEDS_REST:
                    rest = self._rest if error.retry_after is None else error.retry_after
                    self._resting_until[provider.name] = self._clock() + rest
                continue
            reply = Reply(
                message=completion.message,
                parsed=parsed,
                provider=provider.name,
                model=completion.model,
                latency_ms=round((self._clock() - started) * 1000),
                usage=completion.usage,
                estimated_cost_usd=estimate_cost(
                    provider.name, provider.model, completion.usage
                ),
                failures=tuple(failures),
            )
            logger.info(
                "LLM answer from %s, model %s, %d ms, %s, about $%s",
                reply.provider,
                reply.model,
                reply.latency_ms,
                reply.usage,
                reply.estimated_cost_usd,
            )
            return reply
        raise NoAnswerError(tuple(failures), self._seconds_until_next())

    async def _ask(
        self, provider: Provider, request: Request
    ) -> tuple[Completion, BaseModel | None]:
        try:
            async with asyncio.timeout(self._timeout):
                completion = await provider.complete(request)
        except TimeoutError:
            detail = f"no answer in {self._timeout:g} seconds"
            raise ProviderError(provider.name, Failure.TIMEOUT, detail) from None
        try:
            return completion, _check(completion.message, request)
        except ValueError as error:
            # The errors of _check never quote the answer.
            raise ProviderError(provider.name, Failure.MALFORMED, str(error)) from None

    def _seconds_until_next(self) -> int | None:
        waits = [
            self._resting_until[provider.name] - self._clock()
            for provider in self._providers
            if provider.name in self._resting_until
        ]
        return max(0, math.ceil(min(waits))) if waits else None


def _check(message: Message, request: Request) -> BaseModel | None:
    """Raise ValueError unless the answer can be used. Return the parsed response_type."""
    known = {tool.name for tool in request.tools}
    if any(call.name not in known for call in message.tool_calls):
        raise ValueError("it called a tool that does not exist")
    ids = [call.id for call in message.tool_calls]
    if len(set(ids)) != len(ids):
        raise ValueError("two tool calls have the same ID")
    if not message.tool_calls and not message.content.strip():
        raise ValueError(EMPTY)
    if request.response_type is None:
        return None
    try:
        return request.response_type.model_validate_json(message.content)
    except ValidationError as error:
        name = request.response_type.__name__
        raise ValueError(f"it does not fit {name}: {error.error_count()} errors") from None
