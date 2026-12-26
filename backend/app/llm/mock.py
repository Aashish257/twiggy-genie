"""A provider that works offline, for tests and for development without API keys."""

from app.llm.types import Completion, Message, ProviderError, Request, Role, Usage


class MockProvider:
    """Gives prepared answers in order. An error in the list is raised instead."""

    def __init__(
        self,
        *answers: Message | ProviderError,
        name: str = "mock",
        default: str = "This is a mock answer. No language model was used.",
    ) -> None:
        self.name = name
        self.model = "mock"
        self.requests: list[Request] = []  # What it was asked, for tests.
        self._answers = list(answers)
        self._default = Message(Role.ASSISTANT, default)

    async def complete(self, request: Request) -> Completion:
        self.requests.append(request)
        answer = self._answers.pop(0) if self._answers else self._default
        if isinstance(answer, ProviderError):
            raise answer
        return Completion(answer, self.model, Usage(input_tokens=0, output_tokens=0))
