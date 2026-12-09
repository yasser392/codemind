"""A deterministic provider for tests only. Never offered to users."""

from collections.abc import AsyncIterator

from app.llm.base import ChatMessage, ProviderError, ValidationResult


class FakeLLMProvider:
    def __init__(self, answers: list[str] | None = None) -> None:
        self.answers = answers or ["This is a fake answer [S1]."]
        self.calls: list[dict] = []
        self.fail_with: tuple[str, str] | None = None

    async def chat(
        self, messages: list[ChatMessage], *, system: str, max_tokens: int
    ) -> AsyncIterator[str]:
        self.calls.append({"messages": messages, "system": system, "max_tokens": max_tokens})
        if self.fail_with:
            raise ProviderError(*self.fail_with)
        answer = self.answers[min(len(self.calls) - 1, len(self.answers) - 1)]
        for word in answer.split(" "):
            yield word if word == answer.split(" ")[0] else " " + word

    async def list_models(self) -> list[str]:
        return ["fake-1", "fake-2"]

    async def validate(self) -> ValidationResult:
        return ValidationResult(True, "Connected.", await self.list_models())

    async def close(self) -> None:
        pass
