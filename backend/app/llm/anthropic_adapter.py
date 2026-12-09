"""Claude through the official Anthropic SDK."""

from collections.abc import AsyncIterator

import anthropic
import httpx2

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


def _error(error: Exception, key: str | None) -> ProviderError:
    # Messages are written here: SDK messages can quote parts of the request.
    # Only the provider's own reason is added, cleaned by provider_reason.
    if isinstance(error, anthropic.AuthenticationError):
        return ProviderError(
            "provider_auth", "Anthropic rejected the API key. Check it in Settings.", 401
        )
    if isinstance(error, anthropic.PermissionDeniedError):
        return ProviderError("provider_forbidden", "This API key cannot use that model.", 403)
    if isinstance(error, anthropic.NotFoundError):
        return ProviderError(
            "model_not_found", "Anthropic does not offer that model. Pick another in Settings.", 404
        )
    if isinstance(error, anthropic.RateLimitError):
        wait = error.response.headers.get("retry-after")
        return ProviderError(
            "provider_rate_limited", "Anthropic's rate limit was reached." + retry_hint(wait), 429
        )
    if isinstance(error, anthropic.APITimeoutError):
        return ProviderError(
            "provider_timeout", "Anthropic took too long to answer. Try again.", 504
        )
    if isinstance(error, anthropic.APIConnectionError):
        return ProviderError(
            "provider_unreachable", "Anthropic is not reachable. Check your connection."
        )
    if isinstance(error, anthropic.BadRequestError) and (
        too_long := context_error(error.body, key)
    ):
        return too_long
    if isinstance(error, anthropic.BadRequestError):
        text = "Anthropic refused the request as invalid (status 400)."
        reason = provider_reason(error.body, key)
        return ProviderError("provider_bad_request", with_reason(text, reason), 400)
    if isinstance(error, anthropic.APIStatusError):
        text = f"Anthropic returned an error (status {error.status_code})."
        return ProviderError("provider_error", with_reason(text, provider_reason(error.body, key)))
    return ProviderError("provider_error", "The request to Anthropic failed.")


class AnthropicAdapter:
    def __init__(
        self, config: ProviderConfig, http_client: httpx2.AsyncClient | None = None
    ) -> None:
        # No automatic retries: they would silently use up the user's quota.
        self._client = anthropic.AsyncAnthropic(
            api_key=config.api_key, max_retries=0, timeout=120, http_client=http_client
        )
        self._model = config.model

    async def chat(
        self, messages: list[ChatMessage], *, system: str, max_tokens: int
    ) -> AsyncIterator[str]:
        try:
            async with self._client.messages.stream(
                model=self._model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except anthropic.AnthropicError as error:
            raise _error(error, self._client.api_key) from None
        if final.stop_reason == "refusal":
            raise ProviderError(
                "provider_refused", "The model declined to answer this question.", 422
            )

    async def list_models(self) -> list[str]:
        try:
            return sorted([model.id async for model in self._client.models.list()])
        except anthropic.AnthropicError as error:
            raise _error(error, self._client.api_key) from None

    async def validate(self) -> ValidationResult:
        models = await self.list_models()
        return ValidationResult(True, "Connected.", models)

    async def close(self) -> None:
        await self._client.close()
