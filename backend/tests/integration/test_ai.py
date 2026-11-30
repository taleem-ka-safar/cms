from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from tests.integration.conftest import run_jobs, upload_file
from tests.integration.scripted_ai import ScriptedProvider


class Answer(BaseModel):
    ok: bool
    message: str


def _client(provider: Any) -> Any:
    from app.ai.client import AIClient, RateLimiter

    records: list[Any] = []
    client = AIClient(
        provider=provider, model="m", temperature=0.2, max_output_tokens=512, max_retries=3,
        rate_limiter=RateLimiter(100000), usage_sink=records.append, sleep=lambda _s: None,
    )  # fmt: skip
    client.records = records  # type: ignore[attr-defined]
    return client


def _mock(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> list[httpx.Request]:
    from app.ai.providers import base

    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(
        base.AIProvider,
        "_client",
        lambda self: httpx.Client(transport=httpx.MockTransport(wrapped)),
    )
    return seen


def _openai_body(content: str, finish: str = "stop") -> dict[str, Any]:
    return {"model": "gpt-test", "choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7}}  # fmt: skip


def test_openai_retries_rate_limit_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.openai_compat import OpenAICompatibleProvider

    responses = iter([
        httpx.Response(429, json={"error": {"message": "slow down"}}, headers={"retry-after": "0"}),
        httpx.Response(200, json=_openai_body('{"ok": true, "message": "ready"}')),
    ])  # fmt: skip
    seen = _mock(monkeypatch, lambda _r: next(responses))
    client = _client(
        OpenAICompatibleProvider(
            name="openai", api_key="k", base_url=None, timeout=5, structured_output="auto"
        )
    )
    result = client.generate(task="t", system="s", prompt="p", output=Answer)
    assert result.data.ok is True
    body = json.loads(seen[-1].content)
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
    assert seen[-1].headers["authorization"] == "Bearer k"
    usage = client.records[-1]
    assert usage.success and usage.attempts == 2 and usage.input_tokens == 11


def test_openai_adapts_rejected_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.openai_compat import OpenAICompatibleProvider

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "temperature" in body:
            return httpx.Response(
                400, json={"error": {"message": "Unsupported parameter: 'temperature'"}}
            )
        return httpx.Response(200, json=_openai_body('{"ok": true, "message": "ready"}'))

    _mock(monkeypatch, handler)
    client = _client(
        OpenAICompatibleProvider(
            name="openai", api_key="k", base_url=None, timeout=5, structured_output="auto"
        )
    )
    assert client.generate(task="t", system="s", prompt="p", output=Answer).data.message == "ready"


def test_invalid_output_gets_one_repair_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.openai_compat import OpenAICompatibleProvider

    answers = iter(
        ['{"ok": "maybe"}', 'Here you go: ```json\n{"ok": true, "message": "fixed"}\n```']
    )
    seen = _mock(monkeypatch, lambda _r: httpx.Response(200, json=_openai_body(next(answers))))
    client = _client(
        OpenAICompatibleProvider(
            name="openai_compatible",
            api_key=None,
            base_url="http://local/v1",
            timeout=5,
            structured_output="auto",
        )
    )
    result = client.generate(task="t", system="s", prompt="p", output=Answer)
    assert result.data.message == "fixed"
    assert (
        "did not match the required JSON schema"
        in json.loads(seen[-1].content)["messages"][1]["content"]
    )
    assert json.loads(seen[0].content)["response_format"] == {"type": "json_object"}


def test_output_still_invalid_after_repair_is_permanent(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.openai_compat import OpenAICompatibleProvider
    from app.core.errors import PermanentError

    _mock(monkeypatch, lambda _r: httpx.Response(200, json=_openai_body('{"nope": 1}')))
    client = _client(
        OpenAICompatibleProvider(
            name="openai", api_key="k", base_url=None, timeout=5, structured_output="auto"
        )
    )
    with pytest.raises(PermanentError):
        client.generate(task="t", system="s", prompt="p", output=Answer)
    assert client.records[-1].success is False


def test_auth_error_and_truncation_are_permanent(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.openai_compat import OpenAICompatibleProvider
    from app.core.errors import PermanentError

    _mock(monkeypatch, lambda _r: httpx.Response(401, json={"error": {"message": "bad key"}}))
    client = _client(
        OpenAICompatibleProvider(
            name="openai", api_key="k", base_url=None, timeout=5, structured_output="auto"
        )
    )
    with pytest.raises(PermanentError, match="API key"):
        client.generate(task="t", system="s", prompt="p", output=Answer)
    _mock(
        monkeypatch, lambda _r: httpx.Response(200, json=_openai_body('{"ok": tr', finish="length"))
    )
    with pytest.raises(PermanentError, match="token limit"):
        client.generate(task="t", system="s", prompt="p", output=Answer)


def test_server_errors_exhaust_retries_as_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.openai_compat import OpenAICompatibleProvider
    from app.core.errors import RetryableError

    seen = _mock(monkeypatch, lambda _r: httpx.Response(503, json={"error": {"message": "down"}}))
    client = _client(
        OpenAICompatibleProvider(
            name="openai", api_key="k", base_url=None, timeout=5, structured_output="auto"
        )
    )
    with pytest.raises(RetryableError):
        client.generate(task="t", system="s", prompt="p", output=Answer)
    assert len(seen) == 4  # first try + 3 retries


def test_anthropic_tool_use(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.anthropic import AnthropicProvider

    seen = _mock(monkeypatch, lambda _r: httpx.Response(200, json={
        "model": "claude-test", "stop_reason": "tool_use", "usage": {"input_tokens": 5, "output_tokens": 3},
        "content": [{"type": "tool_use", "name": "submit_result", "input": {"ok": True, "message": "hi"}}],
    }))  # fmt: skip
    result = _client(AnthropicProvider(api_key="k", base_url=None, timeout=5)).generate(
        task="t", system="s", prompt="p", output=Answer
    )
    assert result.data.message == "hi"
    body = json.loads(seen[0].content)
    assert body["tool_choice"] == {"type": "tool", "name": "submit_result"}
    assert seen[0].headers["x-api-key"] == "k"


def test_gemini_json_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.providers.gemini import GeminiProvider

    seen = _mock(monkeypatch, lambda _r: httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": '{"ok": true, "message": "g"}'}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2},
    }))  # fmt: skip
    result = _client(GeminiProvider(api_key="k", base_url=None, timeout=5)).generate(
        task="t", system="s", prompt="p", output=Answer
    )
    assert result.data.message == "g"
    assert json.loads(seen[0].content)["generationConfig"]["responseMimeType"] == "application/json"


# ------------------------------------------------------------ workflow


@pytest.fixture()
def ai(env: Any) -> ScriptedProvider:
    from app.ai import registry

    provider = ScriptedProvider()
    registry.set_provider_override(provider)
    return provider


def test_generation_requires_configured_ai(client: Any, docs: Any) -> None:
    result = upload_file(client, docs.make_text_pdf())
    run_jobs()
    response = client.post(
        "/api/generation",
        json={
            "resource_id": result["resource_id"],
            "targets": [{"start_page": 1, "end_page": 2}],
            "tasks": ["mcqs"],
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "ai_not_configured"


def test_full_generation_review_and_regeneration(
    client: Any, docs: Any, ai: ScriptedProvider
) -> None:
    result = upload_file(client, docs.make_text_pdf())
    run_jobs()
    rid = result["resource_id"]
    sections = client.get(f"/api/resources/{rid}/sections").json()["items"]
    vectors = next(s for s in sections if s["title"] == "Chapter 2: Vectors")
    tasks = ["mcqs", "chapter_summary", "study_notes", "topic_explanation", "learning_objectives", "definitions",
             "formulas", "concepts", "revision_notes", "flashcards"]  # fmt: skip
    job = client.post("/api/generation", json={
        "resource_id": rid, "targets": [{"section_id": vectors["id"]}], "tasks": tasks,
        "mcq": {"difficulty_counts": {"easy": 2, "medium": 2, "hard": 1}, "types": ["conceptual", "numerical"]},
        "flashcards_count": 3,
    })  # fmt: skip
    assert job.status_code == 202, job.text
    run_jobs()
    finished = client.get(f"/api/jobs/{job.json()['id']}").json()
    assert finished["status"] == "completed", finished
    assert all(s["status"] == "completed" for s in finished["stages"]), finished["stages"]

    mcqs = client.get("/api/items/mcq", params={"resource_id": rid}).json()["items"]
    assert len(mcqs) == 5
    assert {m["difficulty"] for m in mcqs} == {"easy", "medium", "hard"}
    assert all(m["status"] == "needs_review" for m in mcqs)
    assert all(set(m["source_pages"]) <= {3, 4} for m in mcqs)
    numerical = [m for m in mcqs if m["question_type"] == "numerical"]
    if numerical:
        assert numerical[0]["quality"]["checks"]["numeric"]["status"] == "verified"
    assert all(m["grounding"]["status"] == "grounded" for m in mcqs)

    definitions = client.get(
        "/api/items/knowledge", params={"resource_id": rid, "kind": "definition"}
    ).json()["items"]
    fake = next(d for d in definitions if d["term"] == "flux capacitor")
    assert fake["flagged"] and fake["source_pages"] != [99]  # fabricated page rejected
    real = next(d for d in definitions if d["term"] == "vector")
    assert not real["flagged"]

    content = client.get("/api/items/content", params={"resource_id": rid}).json()["items"]
    assert {c["content_type"] for c in content} == {
        "chapter_summary",
        "study_notes",
        "topic_explanation",
        "learning_objectives",
        "revision_notes",
    }
    summary = next(c for c in content if c["content_type"] == "chapter_summary")
    assert (
        summary["body_markdown"].startswith("## Overview")
        and summary["prompt_version"] == "summary.v1"
    )
    assert summary["model"] == "scripted-model"
    assert client.get("/api/items/flashcard", params={"resource_id": rid}).json()["total"] == 3

    # Review: approve, then regenerate. The approved item stays until the replacement is approved.
    target = mcqs[0]
    approved = client.post(
        f"/api/items/mcq/{target['id']}/status", json={"status": "approved"}
    ).json()
    assert approved["status"] == "approved"
    regen = client.post(f"/api/items/mcq/{target['id']}/regenerate")
    assert regen.status_code == 202
    run_jobs()
    detail = client.get(f"/api/items/mcq/{target['id']}").json()
    assert detail["status"] == "approved"
    assert len(detail["replacements"]) == 1
    replacement = detail["replacements"][0]
    assert replacement["status"] == "needs_review" and replacement["parent_id"] == target["id"]
    client.post(f"/api/items/mcq/{replacement['id']}/status", json={"status": "approved"})
    assert client.get(f"/api/items/mcq/{target['id']}").json()["status"] == "superseded"

    # Editing approved content sends it back to review and records history.
    edited = client.patch(
        f"/api/items/mcq/{replacement['id']}",
        json={"changes": {"explanation": "A clearer explanation of why B is right."}},
    ).json()
    assert edited["status"] == "needs_review" and edited["edited"]
    revisions = client.get(f"/api/items/mcq/{replacement['id']}/revisions").json()["items"]
    assert [r["action"] for r in revisions][:2] == ["edited", "status_changed"]

    bad = client.patch(
        f"/api/items/mcq/{replacement['id']}",
        json={"changes": {"options": ["a", "a"], "correct_index": 5}},
    )
    assert bad.status_code == 422

    usage = client.get("/api/ai/usage").json()
    assert sum(t["calls"] for t in usage["by_task"]) >= len(tasks)


def test_generation_retry_does_not_duplicate(client: Any, docs: Any, ai: ScriptedProvider) -> None:
    result = upload_file(client, docs.make_text_pdf())
    run_jobs()
    rid = result["resource_id"]
    payload = {"resource_id": rid, "targets": [{"start_page": 3, "end_page": 4}], "tasks": ["mcqs"],
               "mcq": {"difficulty_counts": {"medium": 3}}}  # fmt: skip
    job = client.post("/api/generation", json=payload).json()
    run_jobs()
    retried = client.post(f"/api/jobs/{job['id']}/retry", json={"mode": "full"})
    assert retried.status_code == 200
    run_jobs()
    assert client.get("/api/items/mcq", params={"resource_id": rid}).json()["total"] == 3


def test_ai_analysis_suggestions(client: Any, docs: Any, ai: ScriptedProvider) -> None:
    result = upload_file(client, docs.make_text_pdf())
    run_jobs()
    rid = result["resource_id"]
    assert (
        client.post(f"/api/resources/{rid}/reprocess", json={"mode": "analyze"}).status_code == 202
    )
    run_jobs()
    resource = client.get(f"/api/resources/{rid}").json()
    assert resource["ai_status"] == "completed"
    assert resource["analysis"]["result"]["subject"] == "Physics"
    assert resource["suggestions"]["ai"]["subject"]["match_id"]
    applied = client.post(
        f"/api/resources/{rid}/apply-suggestion", json={"field": "subject", "source": "ai"}
    ).json()
    assert applied["subject"]["name"] == "Physics"


def test_ai_connection_test_endpoint(client: Any, ai: ScriptedProvider) -> None:
    response = client.post("/api/settings/ai/test")
    assert response.status_code == 200 and response.json()["ok"] is True


def test_manual_mcq_creation_and_bulk_review(client: Any, docs: Any) -> None:
    result = upload_file(client, docs.make_text_pdf())
    run_jobs()
    created = client.post("/api/items/mcq", json={"data": {
        "resource_id": result["resource_id"], "question": "Which quantity is a vector quantity?",
        "options": ["Mass", "Velocity", "Time", "Energy"], "correct_index": 1,
        "explanation": "Velocity has magnitude and direction.", "difficulty": "easy",
    }})  # fmt: skip
    assert created.status_code == 201
    item = created.json()
    assert item["origin"] == "manual" and item["status"] == "needs_review"
    bulk = client.post(
        "/api/review/bulk",
        json={"items": [{"entity_type": "mcq", "id": item["id"]}], "status": "approved"},
    ).json()
    assert bulk["updated"] == 1
