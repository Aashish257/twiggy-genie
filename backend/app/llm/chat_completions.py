"""Speaks the Chat Completions format, which Groq, Gemini and Cloudflare all accept."""

import json
import uuid
from typing import Any

import httpx2

from app.llm.types import (
    Completion,
    Failure,
    Message,
    ProviderError,
    Request,
    Role,
    ToolCall,
    Usage,
)

# Gemini refuses a tool call without its signature. This documented value replaces the
# signature on calls that another provider made.
_NO_SIGNATURE = {"google": {"thought_signature": "skip_thought_signature_validator"}}

_LONGEST_REST = 24 * 60 * 60.0  # Seconds. Daily limits start again within a day.


class ChatCompletionsProvider:
    def __init__(
        self,
        name: str,
        model: str,
        base_url: str,
        api_key: str,
        http: httpx2.AsyncClient,
        max_output_tokens: int,
        needs_signatures: bool = False,
    ) -> None:
        self.name = name
        self.model = model
        self._url = f"{base_url}/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._http = http
        self._max_output_tokens = max_output_tokens
        self._needs_signatures = needs_signatures

    async def complete(self, request: Request) -> Completion:
        try:
            response = await self._http.post(
                self._url,
                json=self._write_request(request),
                headers=self._headers,
                timeout=None,  # LlmClient limits the time of the whole attempt.
            )
        except httpx2.HTTPError as error:
            raise ProviderError(
                self.name, Failure.UNAVAILABLE, type(error).__name__
            ) from None
        if response.status_code != 200:
            raise self._read_error(response)
        try:
            return self._read_completion(response.json())
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            # Only the kind of error, because its text could quote the conversation.
            raise ProviderError(
                self.name, Failure.MALFORMED, type(error).__name__
            ) from None

    # Our form -> the provider's form

    def _write_request(self, request: Request) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [self._write_message(message) for message in request.messages],
            "max_completion_tokens": self._max_output_tokens,
        }
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
        if request.response_type is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.response_type.__name__,
                    "schema": request.response_type.model_json_schema(),
                },
            }
        return body

    def _write_message(self, message: Message) -> dict[str, Any]:
        written: dict[str, Any] = {"role": message.role, "content": message.content}
        if message.role is Role.TOOL:
            written["tool_call_id"] = message.tool_call_id
        if message.tool_calls:
            written["tool_calls"] = [
                self._write_tool_call(call, is_first=index == 0)
                for index, call in enumerate(message.tool_calls)
            ]
        return written

    def _write_tool_call(self, call: ToolCall, *, is_first: bool) -> dict[str, Any]:
        written: dict[str, Any] = {
            "id": call.id,
            "type": "function",
            "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
        }
        if call.extra is not None and call.extra_from == self.name:
            written["extra_content"] = call.extra
        elif self._needs_signatures and is_first and call.extra_from != self.name:
            written["extra_content"] = _NO_SIGNATURE
        return written

    # The provider's form -> our form

    def _read_completion(self, body: dict[str, Any]) -> Completion:
        choice = body["choices"][0]
        reason = choice.get("finish_reason")
        if reason in ("length", "content_filter"):
            raise ProviderError(self.name, Failure.MALFORMED, f"incomplete: {reason}")
        message = choice["message"]
        calls = tuple(self._read_tool_call(call) for call in message.get("tool_calls") or [])
        content = message.get("content") or ""
        if not isinstance(content, str):
            raise TypeError("The content is not text")
        return Completion(
            message=Message(Role.ASSISTANT, content, calls),
            model=body.get("model") or self.model,
            usage=_read_usage(body.get("usage")),
        )

    def _read_tool_call(self, call: dict[str, Any]) -> ToolCall:
        arguments = call["function"].get("arguments") or "{}"
        if isinstance(arguments, str):
            arguments = json.loads(arguments)
        if not isinstance(arguments, dict):
            raise TypeError("The arguments are not an object")
        return ToolCall(
            id=call.get("id") or f"call_{uuid.uuid4().hex}",
            name=call["function"]["name"],
            arguments=arguments,
            extra=call.get("extra_content"),
            extra_from=self.name,
        )

    def _read_error(self, response: httpx2.Response) -> ProviderError:
        status = response.status_code
        if status == 429:
            failure = Failure.RATE_LIMITED
        elif status == 408:
            failure = Failure.TIMEOUT
        elif status == 400 and "failed_generation" in response.text:
            failure = Failure.MALFORMED  # Groq's model wrote a tool call that is not valid.
        elif status >= 500 or status == 498:  # 498 is Groq's "over capacity".
            failure = Failure.UNAVAILABLE
        else:
            failure = Failure.REJECTED
        retry_after = _read_seconds(response.headers.get("Retry-After"))
        return ProviderError(self.name, failure, f"HTTP {status}", retry_after)


def _read_usage(usage: dict[str, Any] | None) -> Usage | None:
    if not usage:
        return None
    input_tokens = int(usage["prompt_tokens"])
    output_tokens = int(usage.get("completion_tokens") or 0)
    # Some providers count reasoning only in the total.
    total = int(usage.get("total_tokens") or 0)
    return Usage(input_tokens, max(output_tokens, total - input_tokens))


def _read_seconds(value: str | None) -> float | None:
    try:
        return min(max(0.0, float(value)), _LONGEST_REST) if value else None
    except ValueError:
        return None  # It may also be a date, which these providers do not use.
