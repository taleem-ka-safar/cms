"""Provider-agnostic structured generation with retries, rate limiting, validation and
usage accounting. Model output is never trusted: it must parse as JSON and validate
against the task's Pydantic schema, otherwise one repair attempt is made and the call
fails with a clear error."""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.ai.providers.base import AIProvider, AIProviderError, AIRequest, AIResponse, extract_json
from app.core.errors import PermanentError, RetryableError

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class RateLimiter:
    """Minimum interval between requests (per process)."""

    def __init__(self, requests_per_minute: float) -> None:
        self.interval = 60.0 / max(requests_per_minute, 0.1)
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.interval
        if delay > 0:
            time.sleep(delay)


@dataclass
class UsageRecord:
    task: str
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    attempts: int
    success: bool
    error_type: str | None = None
    error_message: str | None = None
    cost_usd: float | None = None


@dataclass
class GenerationResult:
    data: Any
    model: str
    provider: str
    usage: UsageRecord
    raw: list[AIResponse] = field(default_factory=list)


UsageSink = Callable[[UsageRecord], None]


@dataclass
class AIClient:
    provider: AIProvider
    model: str
    temperature: float
    max_output_tokens: int
    max_retries: int
    rate_limiter: RateLimiter
    price_input_per_mtok: float | None = None
    price_output_per_mtok: float | None = None
    usage_sink: UsageSink | None = None
    sleep: Callable[[float], None] = time.sleep

    def _cost(self, input_tokens: int | None, output_tokens: int | None) -> float | None:
        if self.price_input_per_mtok is None or self.price_output_per_mtok is None:
            return None
        if input_tokens is None or output_tokens is None:
            return None
        return round(
            input_tokens / 1e6 * self.price_input_per_mtok
            + output_tokens / 1e6 * self.price_output_per_mtok,
            6,
        )

    def _call(self, request: AIRequest) -> tuple[AIResponse, int]:
        attempts = 0
        while True:
            attempts += 1
            self.rate_limiter.wait()
            try:
                return self.provider.generate(request), attempts
            except AIProviderError as exc:
                if not exc.retryable or attempts > self.max_retries:
                    raise
                delay = (
                    exc.retry_after
                    if exc.retry_after is not None
                    else min(60.0, 2.0 * 2 ** (attempts - 1))
                )
                delay = min(120.0, delay) * random.uniform(0.9, 1.3)  # noqa: S311 - jitter
                logger.warning(
                    "AI call failed (%s); retry %d in %.1fs", exc.message, attempts, delay
                )
                self.sleep(delay)

    def generate(
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        output: type[T],
        model: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> GenerationResult:
        request = AIRequest(
            task=task,
            system=system,
            prompt=prompt,
            schema=output.model_json_schema(),
            schema_name=output.__name__,
            model=model or self.model,
            temperature=self.temperature if temperature is None else temperature,
            max_output_tokens=max_output_tokens or self.max_output_tokens,
        )
        started = time.monotonic()
        responses: list[AIResponse] = []
        total_attempts = 0
        tokens_in = tokens_out = 0
        have_tokens = True

        def account(response: AIResponse) -> None:
            nonlocal tokens_in, tokens_out, have_tokens
            responses.append(response)
            if response.input_tokens is None or response.output_tokens is None:
                have_tokens = False
            tokens_in += response.input_tokens or 0
            tokens_out += response.output_tokens or 0

        def record(success: bool, error: Exception | None = None) -> UsageRecord:
            usage = UsageRecord(
                task=task,
                provider=self.provider.name,
                model=request.model,
                input_tokens=tokens_in if responses and have_tokens else None,
                output_tokens=tokens_out if responses and have_tokens else None,
                latency_ms=int((time.monotonic() - started) * 1000),
                attempts=total_attempts,
                success=success,
                error_type=type(error).__name__ if error else None,
                error_message=(getattr(error, "message", None) or str(error))[:1000]
                if error
                else None,
            )
            usage.cost_usd = self._cost(usage.input_tokens, usage.output_tokens)
            if self.usage_sink is not None:
                try:
                    self.usage_sink(usage)
                except Exception:
                    logger.exception("could not record AI usage")
            return usage

        try:
            response, attempts = self._call(request)
            total_attempts += attempts
            account(response)
            try:
                parsed = self._validate(response, output)
            except (ValueError, ValidationError) as first_error:
                repair = AIRequest(
                    **{
                        **request.__dict__,
                        "prompt": _repair_prompt(request.prompt, response.text, first_error),
                        "temperature": 0.0,
                    }
                )
                response, attempts = self._call(repair)
                total_attempts += attempts
                account(response)
                try:
                    parsed = self._validate(response, output)
                except (ValueError, ValidationError) as second_error:
                    raise PermanentError(
                        f"The AI response did not match the expected structure after a repair attempt: "
                        f"{_short_error(second_error)}"
                    ) from second_error
        except AIProviderError as exc:
            record(False, exc)
            if exc.retryable:
                raise RetryableError(exc.message) from exc
            raise PermanentError(exc.message) from exc
        except PermanentError as exc:
            record(False, exc)
            raise
        usage = record(True)
        return GenerationResult(
            data=parsed,
            model=responses[-1].model,
            provider=self.provider.name,
            usage=usage,
            raw=responses,
        )

    @staticmethod
    def _validate(response: AIResponse, output: type[T]) -> T:
        data = response.data if response.data is not None else extract_json(response.text)
        return output.model_validate(data)


def _short_error(error: Exception) -> str:
    if isinstance(error, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()[:6]]
        return "; ".join(parts)
    return str(error)[:300]


def _repair_prompt(original: str, bad_output: str, error: Exception) -> str:
    return (
        f"{original}\n\n---\nYour previous answer could not be used because it did not match the required "
        f"JSON schema. Problems: {_short_error(error)}\n\nPrevious answer (truncated):\n"
        f"{bad_output[:4000]}\n\nReturn the corrected JSON object only."
    )


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
