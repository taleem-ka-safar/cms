"""Anthropic Messages API. Structured output via a forced tool call whose input schema
is the task's JSON schema."""

from __future__ import annotations

import json
import time

import httpx

from app.ai.providers.base import (
    AIProvider,
    AIProviderError,
    AIRequest,
    AIResponse,
    OutputTruncated,
    inline_refs,
    raise_for_status,
)

ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2023-06-01"
TOOL_NAME = "submit_result"


class AnthropicProvider(AIProvider):
    name = "anthropic"

    def __init__(self, *, api_key: str | None, base_url: str | None, timeout: float) -> None:
        super().__init__(
            api_key=api_key, base_url=(base_url or ANTHROPIC_BASE_URL).rstrip("/"), timeout=timeout
        )

    def generate(self, request: AIRequest) -> AIResponse:
        schema = inline_refs(request.schema)
        schema.pop("title", None)
        body: dict[str, object] = {
            "model": request.model,
            "max_tokens": request.max_output_tokens,
            "system": request.system,
            "messages": [{"role": "user", "content": request.prompt}],
            "tools": [
                {
                    "name": TOOL_NAME,
                    "description": f"Submit the {request.schema_name} result as structured data.",
                    "input_schema": schema,
                }
            ],
            "tool_choice": {"type": "tool", "name": TOOL_NAME},
        }
        if request.temperature is not None:
            body["temperature"] = min(request.temperature, 1.0)
        headers = {
            "x-api-key": self.api_key or "",
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        started = time.monotonic()
        try:
            with self._client() as client:
                response = client.post(f"{self.base_url}/messages", json=body, headers=headers)
        except httpx.TimeoutException as exc:
            raise AIProviderError("anthropic request timed out", retryable=True) from exc
        except httpx.TransportError as exc:
            raise AIProviderError(f"anthropic network error: {exc}", retryable=True) from exc
        if response.status_code == 529:  # overloaded
            raise AIProviderError("anthropic is overloaded", retryable=True, status_code=529)
        raise_for_status(response, "anthropic")
        payload = response.json()
        if payload.get("stop_reason") == "max_tokens":
            raise OutputTruncated()
        data = None
        text_parts: list[str] = []
        for block in payload.get("content", []):
            if block.get("type") == "tool_use" and block.get("name") == TOOL_NAME:
                data = block.get("input")
            elif block.get("type") == "text":
                text_parts.append(block.get("text", ""))
        usage = payload.get("usage") or {}
        return AIResponse(
            text=json.dumps(data, ensure_ascii=False) if data is not None else "".join(text_parts),
            data=data,
            model=str(payload.get("model") or request.model),
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            finish_reason=payload.get("stop_reason"),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
