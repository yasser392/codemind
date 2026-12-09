"""OpenAI and every service with an OpenAI-compatible API: Gemini, Groq, Ollama, custom."""

from collections.abc import AsyncIterator

import httpx
import openai

from app.llm.base import (
    ChatMessage,
    ProviderConfig,
    ProviderError,
    ValidationResult,
    context_error,
    provider_reason,
    retry_hint,
    with_reason,
)
from app.llm.net import CheckedTarget, PinnedTransport

BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://localhost:11434/v1",
}
LABELS = {
    "openai": "OpenAI",
    "gemini": "Gemini",
    "groq": "Groq",
    "ollama": "Ollama",
    "custom": "The provider",
}


def _error(error: Exception, label: str, key: str | None) -> ProviderError:
    if isinstance(error, openai.AuthenticationError):
        return ProviderError(
            "provider_auth", f"{label} rejected the API key. Check it in Settings.", 401
        )
    if isinstance(error, openai.PermissionDeniedError):
        return ProviderError("provider_forbidden", "This API key cannot use that model.", 403)
    if isinstance(error, openai.NotFoundError):
        return ProviderError(
            "model_not_found", f"{label} does not offer that model. Pick another in Settings.", 404
        )
    if isinstance(error, openai.RateLimitError):
        wait = error.response.headers.get("retry-after")
        return ProviderError(
            "provider_rate_limited", f"{label}'s rate limit was reached." + retry_hint(wait), 429
        )
    if isinstance(error, openai.APITimeoutError):
        return ProviderError(
            "provider_timeout", f"{label} took too long to answer. Try again.", 504
        )
    if isinstance(error, openai.APIConnectionError):
        return ProviderError(
            "provider_unreachable", f"{label} is not reachable at the configured address."
        )
    if isinstance(error, openai.BadRequestError) and (too_long := context_error(error.body, key)):
        return too_long
    if isinstance(error, openai.APIStatusError):
        text = f"{label} returned an error (status {error.status_code})."
        return ProviderError("provider_error", with_reason(text, provider_reason(error.body, key)))
    return ProviderError("provider_error", f"The request to {label} failed.")


class OpenAICompatibleAdapter:
    def __init__(
        self,
        config: ProviderConfig,
        target: CheckedTarget | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._label = LABELS.get(config.provider, "The provider")
        base_url = BASE_URLS.get(config.provider)
        if target is not None:
            # User-supplied address: connect only to the address that was checked.
            base_url = target.url
            http_client = httpx.AsyncClient(
                transport=PinnedTransport(target),
                follow_redirects=False,
                trust_env=False,
                timeout=120,
            )
        self._client = openai.AsyncOpenAI(
            api_key=config.api_key or "unused",  # Ollama needs no key
            base_url=base_url,
            max_retries=0,
            timeout=120,
            http_client=http_client,
        )
        self._model = config.model

    async def chat(
        self, messages: list[ChatMessage], *, system: str, max_tokens: int
    ) -> AsyncIterator[str]:
        try:
            stream = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "system", "content": system}, *messages],
                max_tokens=max_tokens,
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except openai.OpenAIError as error:
            raise _error(error, self._label, self._client.api_key) from None
        except httpx.HTTPError as error:
            raise ProviderError(
                "provider_unreachable", f"{self._label} is not reachable."
            ) from error

    async def list_models(self) -> list[str]:
        try:
            return sorted([model.id async for model in self._client.models.list()])
        except openai.OpenAIError as error:
            raise _error(error, self._label, self._client.api_key) from None
        except httpx.HTTPError as error:
            raise ProviderError(
                "provider_unreachable", f"{self._label} is not reachable."
            ) from error

    async def validate(self) -> ValidationResult:
        models = await self.list_models()
        return ValidationResult(True, "Connected.", models)

    async def close(self) -> None:
        await self._client.close()
