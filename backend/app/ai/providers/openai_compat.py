"""OpenAI Chat Completions API and compatible servers.

`openai` targets api.openai.com. `openai_compatible` works with any server exposing the
same API through AI_BASE_URL: OpenRouter, Groq, Together, DeepSeek, Mistral, Azure-style
gateways, or local Ollama / LM Studio / vLLM.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.ai.providers.base import (
    AIProvider,
    AIProviderError,
    AIRequest,
    AIResponse,
    OutputTruncated,
    extract_json,
    raise_for_status,
    strict_schema,
)

OPENAI_BASE_URL = "https://api.openai.com/v1"


class OpenAICompatibleProvider(AIProvider):
    def __init__(
        self,
        *,
        name: str,
        api_key: str | None,
        base_url: str | None,
        timeout: float,
        structured_output: str,
    ) -> None:
        super().__init__(
            api_key=api_key, base_url=(base_url or OPENAI_BASE_URL).rstrip("/"), timeout=timeout
        )
        self.name = name
        if structured_output == "auto":
            structured_output = "json_schema" if name == "openai" else "json_object"
        self.structured_output = structured_output
        # Adapted at runtime when a server rejects a parameter.
        self._limit_param = "max_completion_tokens" if name == "openai" else "max_tokens"
        self._send_temperature = True

    def _body(self, request: AIRequest, mode: str) -> dict[str, Any]:
        system = request.system
        if mode != "json_schema":
            system += (
                "\n\nRespond with a single JSON object that validates against this JSON Schema. "
                "Do not include any text outside the JSON.\n" + _schema_text(request.schema)
            )
        body: dict[str, Any] = {
            "model": request.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": request.prompt},
            ],
            self._limit_param: request.max_output_tokens,
        }
        if self._send_temperature and request.temperature is not None:
            body["temperature"] = request.temperature
        if mode == "json_schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name,
                    "schema": strict_schema(request.schema),
                    "strict": True,
                },
            }
        elif mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        return body

    def generate(self, request: AIRequest) -> AIResponse:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        mode = self.structured_output
        started = time.monotonic()
        adaptations = 0
        while True:
            try:
                with self._client() as client:
                    response = client.post(
                        f"{self.base_url}/chat/completions",
                        json=self._body(request, mode),
                        headers=headers,
                    )
            except httpx.TimeoutException as exc:
                raise AIProviderError(f"{self.name} request timed out", retryable=True) from exc
            except httpx.TransportError as exc:
                raise AIProviderError(f"{self.name} network error: {exc}", retryable=True) from exc
            if response.status_code == 400 and adaptations < 3:
                text = response.text.lower()
                if "temperature" in text and self._send_temperature:
                    self._send_temperature = False
                    adaptations += 1
                    continue
                if "max_tokens" in text and self._limit_param == "max_tokens":
                    self._limit_param = "max_completion_tokens"
                    adaptations += 1
                    continue
                if "max_completion_tokens" in text and self._limit_param == "max_completion_tokens":
                    self._limit_param = "max_tokens"
                    adaptations += 1
                    continue
                if "response_format" in text or "json_schema" in text:
                    mode = "json_object" if mode == "json_schema" else "prompt"
                    self.structured_output = mode
                    adaptations += 1
                    continue
            raise_for_status(response, self.name)
            break
        payload = response.json()
        choices = payload.get("choices") or []
        if not choices:
            raise AIProviderError(f"{self.name} returned no choices", retryable=True)
        choice = choices[0]
        message = choice.get("message") or {}
        if message.get("refusal"):
            raise AIProviderError(
                f"The model refused the request: {message['refusal']}", retryable=False
            )
        finish = choice.get("finish_reason")
        content = message.get("content") or ""
        if isinstance(content, list):  # some servers return content parts
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if finish == "length":
            raise OutputTruncated()
        usage = payload.get("usage") or {}
        try:
            data = extract_json(content)
        except ValueError:
            data = None
        return AIResponse(
            text=content,
            data=data,
            model=str(payload.get("model") or request.model),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            finish_reason=finish,
            latency_ms=int((time.monotonic() - started) * 1000),
        )


def _schema_text(schema: dict[str, Any]) -> str:
    import json

    return json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
