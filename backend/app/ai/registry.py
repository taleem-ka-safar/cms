"""Builds the configured AI client from environment settings (never from the UI)."""

from __future__ import annotations

from typing import Any

from app.ai.client import AIClient, RateLimiter, UsageSink
from app.ai.providers.anthropic import AnthropicProvider
from app.ai.providers.base import AIProvider
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.openai_compat import OpenAICompatibleProvider
from app.core.config import Settings, get_settings

_limiter: RateLimiter | None = None


def ai_configuration_problems(settings: Settings | None = None) -> list[str]:
    settings = settings or get_settings()
    if settings.ai_provider == "none":
        return ["AI_PROVIDER is not set. AI features are disabled; everything else works."]
    problems = []
    if not settings.ai_model:
        problems.append("AI_MODEL is not set.")
    needs_key = settings.ai_provider in {"openai", "anthropic", "gemini"}
    if needs_key and not settings.resolved_ai_api_key:
        problems.append("AI_API_KEY is not set.")
    if settings.ai_provider == "openai_compatible" and not settings.ai_base_url:
        problems.append("AI_BASE_URL is required for an OpenAI-compatible provider.")
    return problems


def ai_status(settings: Settings | None = None) -> dict[str, Any]:
    """Safe-to-display AI configuration (no secrets)."""
    settings = settings or get_settings()
    problems = ai_configuration_problems(settings)
    return {
        "provider": settings.ai_provider,
        "model": settings.ai_model,
        "base_url": settings.ai_base_url,
        "api_key_configured": bool(settings.resolved_ai_api_key),
        "configured": not problems,
        "problems": problems,
        "temperature": settings.ai_temperature,
        "max_output_tokens": settings.ai_max_output_tokens,
        "requests_per_minute": settings.ai_requests_per_minute,
        "structured_output": settings.ai_structured_output,
        "pricing_configured": settings.ai_price_input_per_mtok is not None
        and settings.ai_price_output_per_mtok is not None,
    }


def build_provider(settings: Settings) -> AIProvider:
    key = settings.resolved_ai_api_key
    if settings.ai_provider in {"openai", "openai_compatible"}:
        return OpenAICompatibleProvider(
            name=settings.ai_provider,
            api_key=key,
            base_url=settings.ai_base_url,
            timeout=settings.ai_timeout_seconds,
            structured_output=settings.ai_structured_output,
        )
    if settings.ai_provider == "anthropic":
        return AnthropicProvider(
            api_key=key, base_url=settings.ai_base_url, timeout=settings.ai_timeout_seconds
        )
    if settings.ai_provider == "gemini":
        return GeminiProvider(
            api_key=key, base_url=settings.ai_base_url, timeout=settings.ai_timeout_seconds
        )
    raise ValueError(f"unknown AI provider {settings.ai_provider}")


# Tests can replace the factory to inject a scripted provider.
_provider_override: AIProvider | None = None


def set_provider_override(provider: AIProvider | None) -> None:
    global _provider_override
    _provider_override = provider


def get_ai_client(usage_sink: UsageSink | None = None) -> AIClient | None:
    global _limiter
    settings = get_settings()
    if _provider_override is None and ai_configuration_problems(settings):
        return None
    if _limiter is None:
        per_process = settings.ai_requests_per_minute / max(1, settings.worker_concurrency)
        _limiter = RateLimiter(per_process)
    provider = _provider_override or build_provider(settings)
    return AIClient(
        provider=provider,
        model=settings.ai_model or "test-model",
        temperature=settings.ai_temperature,
        max_output_tokens=settings.ai_max_output_tokens,
        max_retries=settings.ai_max_retries,
        rate_limiter=_limiter,
        price_input_per_mtok=settings.ai_price_input_per_mtok,
        price_output_per_mtok=settings.ai_price_output_per_mtok,
        usage_sink=usage_sink,
    )


def ai_available() -> bool:
    return _provider_override is not None or not ai_configuration_problems()
