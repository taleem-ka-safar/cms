"""Provider-independent AI interface.

Providers only translate a structured-output request into one HTTP call and return the
raw result. Retries, rate limiting, JSON extraction, schema validation, repair and usage
accounting live in `app.ai.client.AIClient`, identical for every provider.
"""

from __future__ import annotations

import copy
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class AIRequest:
    task: str
    system: str
    prompt: str
    schema: dict[str, Any]
    schema_name: str
    model: str
    temperature: float | None
    max_output_tokens: int


@dataclass
class AIResponse:
    text: str
    data: Any | None
    model: str
    input_tokens: int | None
    output_tokens: int | None
    finish_reason: str | None
    latency_ms: int


class AIProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.status_code = status_code
        self.retry_after = retry_after


class OutputTruncated(AIProviderError):
    def __init__(self) -> None:
        super().__init__(
            "The model stopped before finishing its answer (output token limit). "
            "Reduce the batch size or raise AI_MAX_OUTPUT_TOKENS.",
            retryable=False,
        )


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def raise_for_status(response: httpx.Response, provider: str) -> None:
    if response.status_code < 400:
        return
    try:
        body = response.json()
        detail = body.get("error", body)
        if isinstance(detail, dict):
            detail = detail.get("message") or json.dumps(detail)[:500]
    except ValueError:
        detail = response.text[:500]
    status = response.status_code
    retryable = status in {408, 409, 425, 429} or status >= 500
    message = f"{provider} API error {status}: {detail}"
    if status in {401, 403}:
        message = f"{provider} rejected the API key ({status}). Check AI_API_KEY."
    elif status == 404:
        message = f"{provider} returned 404: {detail}. Check AI_MODEL and AI_BASE_URL."
    raise AIProviderError(
        message,
        retryable=retryable,
        status_code=status,
        retry_after=parse_retry_after(response.headers.get("retry-after")),
    )


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve local `$ref`s into a self-contained schema (no `$defs`)."""
    defs = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                target = copy.deepcopy(defs[ref.split("/")[-1]])
                merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
                return resolve(merged)
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


_UNSUPPORTED_STRICT = {"default", "title", "minLength", "maxLength", "pattern", "format", "minimum", "maximum", "minItems", "maxItems", "exclusiveMinimum", "exclusiveMaximum"}  # fmt: skip


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Transform a JSON schema for OpenAI strict structured outputs: every property
    required, `additionalProperties: false`, unsupported keywords removed. Constraints
    removed here are still enforced by Pydantic validation afterwards."""

    def visit(node: Any) -> Any:
        if isinstance(node, dict):
            out = {k: visit(v) for k, v in node.items() if k not in _UNSUPPORTED_STRICT}
            if out.get("type") == "object" or "properties" in out:
                props = out.get("properties", {})
                out["required"] = list(props.keys())
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [visit(v) for v in node]
        return node

    return visit(inline_refs(schema))


def extract_json(text: str) -> Any:
    """Parse JSON from model text, tolerating code fences and surrounding prose."""
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.S)
    if fence:
        stripped = fence.group(1).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    start = min((i for i in (stripped.find("{"), stripped.find("[")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError("no JSON object found in model output")
    end = max(stripped.rfind("}"), stripped.rfind("]"))
    return json.loads(stripped[start : end + 1])


class AIProvider(ABC):
    name: str

    def __init__(self, *, api_key: str | None, base_url: str | None, timeout: float) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.timeout = timeout

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=httpx.Timeout(self.timeout, connect=15.0))

    @abstractmethod
    def generate(self, request: AIRequest) -> AIResponse: ...

    def describe(self) -> dict[str, Any]:
        return {"provider": self.name, "base_url": self.base_url}
