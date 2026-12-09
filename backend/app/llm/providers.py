"""Builds a provider from the request headers. Keys exist only for that request."""

import asyncio
from typing import get_args

from fastapi import Request

from app.config import Settings
from app.errors import AppError
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.base import LLMProvider, ProviderConfig, ProviderName
from app.llm.net import check_base_url
from app.llm.openai_adapter import OpenAICompatibleAdapter

USER_PROVIDERS = [p for p in get_args(ProviderName) if p != "fake"]
NEEDS_KEY = {"anthropic", "openai", "gemini", "groq"}


def config_from_headers(request: Request) -> ProviderConfig:
    headers = request.headers
    provider = headers.get("x-llm-provider", "").strip().lower()
    if not provider:
        raise AppError(
            "provider_required", "Configure a language model provider in Settings first.", 400
        )
    if provider not in get_args(ProviderName):
        raise AppError("provider_unknown", f"Unknown provider {provider!r}.", 400)
    key = headers.get("x-llm-key", "").strip()
    model = headers.get("x-llm-model", "").strip()
    if provider in NEEDS_KEY and not key:
        raise AppError(
            "provider_key_missing", "Enter an API key for this provider in Settings.", 400
        )
    if len(key) > 500 or len(model) > 200:
        raise AppError("provider_invalid", "The provider settings are too long.", 400)
    return ProviderConfig(
        provider,  # type: ignore[arg-type]
        key,
        model,
        headers.get("x-llm-base-url", "").strip() or None,
    )


async def build_provider(request: Request, *, need_model: bool = True) -> LLMProvider:
    override = getattr(request.app.state, "provider_override", None)
    config = config_from_headers(request)
    if config.provider == "fake":
        if override is None:
            raise AppError("provider_unknown", "Unknown provider 'fake'.", 400)
        return override
    if need_model and not config.model:
        raise AppError("model_required", "Choose a model in Settings.", 400)
    settings: Settings = request.app.state.settings
    if config.provider == "anthropic":
        return AnthropicAdapter(config)
    target = None
    if config.provider in ("custom", "ollama"):
        url = config.base_url or (
            "http://localhost:11434/v1" if config.provider == "ollama" else ""
        )
        if not url:
            raise AppError(
                "base_url_required", "Enter the base URL of your provider in Settings.", 400
            )
        target = await asyncio.to_thread(
            check_base_url, url, allow_local=settings.allow_local_providers
        )
    return OpenAICompatibleAdapter(config, target)
