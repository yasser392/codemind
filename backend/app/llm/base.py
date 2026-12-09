"""One interface for every language model provider."""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol, TypedDict

from app.errors import AppError
from app.logging_config import REDACTED, redact

ProviderName = Literal["anthropic", "openai", "gemini", "groq", "ollama", "custom", "fake"]


class ChatMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class ProviderConfig:
    """Lives only for one request. The key is never stored or logged."""

    provider: ProviderName
    api_key: str
    model: str
    base_url: str | None = None

    def __repr__(self) -> str:  # keeps the key out of tracebacks and debug output
        return f"ProviderConfig(provider={self.provider!r}, model={self.model!r})"


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    message: str
    models: list[str]


class LLMProvider(Protocol):
    def chat(
        self, messages: list[ChatMessage], *, system: str, max_tokens: int
    ) -> AsyncIterator[str]: ...

    async def list_models(self) -> list[str]: ...

    async def validate(self) -> ValidationResult: ...

    async def close(self) -> None: ...


class ProviderError(AppError):
    """A provider failure with a message that is safe to show. Never includes the key."""

    def __init__(self, code: str, message: str, status: int = 502) -> None:
        super().__init__(code, message, status)


REASON_CHARS = 300


def _error_object(body: object) -> object:
    if isinstance(body, list) and body:
        body = body[0]  # Gemini wraps the error in a list
    if isinstance(body, dict) and "error" in body:
        body = body["error"]
    return body


def provider_reason(body: object, key: str | None) -> str:
    """The provider's own explanation of a failed request, safe to show.

    Takes only the error's `message` field, removes the key and anything key-like,
    and shortens it, because it may quote parts of the request.
    """
    body = _error_object(body)
    message = body.get("message") if isinstance(body, dict) else body
    if not isinstance(message, str):
        return ""
    if key:
        message = message.replace(key, REDACTED)
    message = " ".join(redact(message).split())
    if len(message) > REASON_CHARS:
        message = message[: REASON_CHARS - 1].rstrip() + "…"
    return message


def with_reason(text: str, reason: str) -> str:
    """Appends the provider's explanation, when it gave one."""
    return f"{text} The provider said: {reason}" if reason else text


# How providers say the prompt plus the room for the answer exceed the model's window:
# Groq, OpenAI, Anthropic and Gemini in that order, then a generic phrase.
_CONTEXT_MESSAGE = re.compile(
    r"(?i)reduce the length of the messages|maximum context length|prompt is too long"
    r"|exceeds the maximum number of tokens|context window"
)
CONTEXT_TOO_LONG = (
    "The request is too long for this model's context window. CodeMind sends up to about "
    "10,000 tokens (code from the repository plus room for the answer), so choose a model "
    "with a context window of at least 16,000 tokens in Settings."
)


def context_error(body: object, key: str | None) -> ProviderError | None:
    """A clear error when a bad request was refused for its length, else None."""
    error = _error_object(body)
    if not isinstance(error, dict):
        return None
    message = error.get("message")
    too_long = error.get("code") == "context_length_exceeded" or (
        isinstance(message, str) and _CONTEXT_MESSAGE.search(message) is not None
    )
    if not too_long:
        return None
    return ProviderError(
        "context_too_long", with_reason(CONTEXT_TOO_LONG, provider_reason(body, key)), 400
    )


def retry_hint(seconds: str | None) -> str:
    return f" Try again in {seconds} s." if seconds and seconds.isdigit() else " Try again later."
