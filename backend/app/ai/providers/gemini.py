"""Google Gemini (Generative Language API) with JSON response mode."""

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
    extract_json,
    inline_refs,
    raise_for_status,
)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider(AIProvider):
    name = "gemini"

    def __init__(self, *, api_key: str | None, base_url: str | None, timeout: float) -> None:
        super().__init__(
            api_key=api_key, base_url=(base_url or GEMINI_BASE_URL).rstrip("/"), timeout=timeout
        )

    def generate(self, request: AIRequest) -> AIResponse:
        schema_text = json.dumps(
            inline_refs(request.schema), ensure_ascii=False, separators=(",", ":")
        )
        system = f"{request.system}\n\nRespond with one JSON object that validates against this JSON Schema:\n{schema_text}"
        config: dict[str, object] = {
            "maxOutputTokens": request.max_output_tokens,
            "responseMimeType": "application/json",
        }
        if request.temperature is not None:
            config["temperature"] = request.temperature
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": request.prompt}]}],
            "generationConfig": config,
        }
        url = f"{self.base_url}/models/{request.model}:generateContent"
        started = time.monotonic()
        try:
            with self._client() as client:
                response = client.post(
                    url, json=body, headers={"x-goog-api-key": self.api_key or ""}
                )
        except httpx.TimeoutException as exc:
            raise AIProviderError("gemini request timed out", retryable=True) from exc
        except httpx.TransportError as exc:
            raise AIProviderError(f"gemini network error: {exc}", retryable=True) from exc
        raise_for_status(response, "gemini")
        payload = response.json()
        candidates = payload.get("candidates") or []
        if not candidates:
            feedback = payload.get("promptFeedback") or {}
            raise AIProviderError(
                f"gemini returned no candidates ({feedback.get('blockReason', 'unknown')})",
                retryable=False,
            )
        candidate = candidates[0]
        finish = candidate.get("finishReason")
        if finish == "MAX_TOKENS":
            raise OutputTruncated()
        text = "".join(
            part.get("text", "") for part in (candidate.get("content") or {}).get("parts", [])
        )
        try:
            data = extract_json(text)
        except ValueError:
            data = None
        usage = payload.get("usageMetadata") or {}
        return AIResponse(
            text=text,
            data=data,
            model=request.model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            finish_reason=finish,
            latency_ms=int((time.monotonic() - started) * 1000),
        )
