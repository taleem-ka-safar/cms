from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from typing import Any

import pytest

from tests.integration.conftest import run_jobs, upload_file
from tests.integration.scripted_ai import ScriptedProvider


@pytest.fixture()
def generated(client: Any, docs: Any, env: Any) -> dict[str, Any]:
    from app.ai import registry

    registry.set_provider_override(ScriptedProvider())
    result = upload_file(client, docs.make_photo_pdf())
    run_jobs()
    rid = result["resource_id"]
    client.post("/api/generation", json={"resource_id": rid, "targets": [{"start_page": 1, "end_page": 1}],
                                         "tasks": ["mcqs", "chapter_summary"], "mcq": {"difficulty_counts": {"easy": 3}}})  # fmt: skip
    run_jobs()
    mcqs = client.get("/api/items/mcq", params={"resource_id": rid}).json()["items"]
    client.post(f"/api/items/mcq/{mcqs[0]['id']}/status", json={"status": "approved"})
    content = client.get("/api/items/content", params={"resource_id": rid}).json()["items"]
    client.post(f"/api/items/content/{content[0]['id']}/status", json={"status": "approved"})
    return {"resource_id": rid, "mcqs": mcqs}


def test_package_structure_manifest_and_payload(client: Any, generated: dict[str, Any]) -> None:
    rid = generated["resource_id"]
    export = client.post("/api/exports", json={"scope": "resources", "resource_ids": [rid], "mcq_formats": ["json", "csv", "xlsx", "md", "pdf"],
                                               "content_formats": ["md", "pdf"], "mark_exported": True})  # fmt: skip
    assert export.status_code == 202, export.text
    run_jobs()
    detail = client.get(f"/api/exports/{export.json()['id']}").json()
    assert detail["status"] == "completed", detail
    archive = zipfile.ZipFile(io.BytesIO(client.get(detail["download_url"]).content))
    names = archive.namelist()
    root = names[0].split("/")[0]
    for expected in ("manifest.json", "metadata.json", "payload.json", "README.txt", "extracted/pages.json",
                     "extracted/text-raw.txt", "mcqs/mcqs.csv", "mcqs/mcqs.xlsx", "mcqs/mcqs.pdf", "structure/outline.json",
                     "learning-content/learning-content.json", "learning-content/learning-content.pdf", "sources/references.json"):  # fmt: skip
        assert f"{root}/{expected}" in names, expected
    assert any(n.startswith(f"{root}/original/") for n in names)
    assert any(n.startswith(f"{root}/optimized/") for n in names)

    manifest = json.loads(archive.read(f"{root}/manifest.json"))
    for entry in manifest["files"]:
        data = archive.read(f"{root}/{entry['path']}")
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], entry["path"]

    payload = json.loads(archive.read(f"{root}/payload.json"))
    from app.exports.payload import ResourcePayloadV1

    ResourcePayloadV1.model_validate(payload)
    assert payload["review_filter"] == "approved"
    assert len(payload["mcqs"]) == 1  # only the approved MCQ
    assert payload["mcqs"][0]["source"]["pages"] == [1]
    assert payload["mcqs"][0]["provenance"]["model"] == "scripted-model"
    original = next(f for f in payload["files"] if f["role"] == "original")
    assert (
        hashlib.sha256(archive.read(f"{root}/{original['path']}")).hexdigest() == original["sha256"]
    )

    rows = list(csv.reader(io.StringIO(archive.read(f"{root}/mcqs/mcqs.csv").decode("utf-8-sig"))))
    assert rows[0][1] == "question" and len(rows) == 2
    exported = client.get(f"/api/items/mcq/{generated['mcqs'][0]['id']}").json()
    assert exported["status"] == "exported"


def test_direct_mcq_downloads(client: Any, generated: dict[str, Any]) -> None:
    rid = generated["resource_id"]
    for fmt, marker in (
        ("json", b"["),
        ("csv", b"\xef\xbb\xbfid,question"),
        ("md", b"# "),
        ("pdf", b"%PDF"),
        ("xlsx", b"PK"),
    ):
        response = client.get(
            f"/api/resources/{rid}/export/mcqs", params={"format": fmt, "statuses": "all"}
        )
        assert response.status_code == 200, (fmt, response.text[:200])
        assert response.content.startswith(marker), fmt
        assert "attachment" in response.headers["content-disposition"]
    none = client.get(
        f"/api/resources/{rid}/export/mcqs", params={"format": "csv", "statuses": "approved"}
    )
    assert none.status_code == 200


def test_direct_content_downloads(client: Any, generated: dict[str, Any]) -> None:
    rid = generated["resource_id"]
    md = client.get(f"/api/resources/{rid}/export/content", params={"format": "md"})
    assert md.status_code == 200 and "## Overview" in md.text
    pdf = client.get(f"/api/resources/{rid}/export/content", params={"format": "pdf"})
    assert pdf.content.startswith(b"%PDF")


def test_batch_export_without_ai(client: Any, docs: Any) -> None:
    batch = client.post("/api/batches", json={"name": "Week 1"}).json()
    upload_file(client, docs.make_text_pdf(), batch_id=batch["id"])
    upload_file(client, docs.make_photo_jpeg(), batch_id=batch["id"])
    run_jobs()
    export = client.post("/api/exports", json={"scope": "batch", "batch_id": batch["id"]}).json()
    run_jobs()
    detail = client.get(f"/api/exports/{export['id']}").json()
    assert detail["status"] == "completed" and detail["item_counts"]["resources"] == 2
    archive = zipfile.ZipFile(io.BytesIO(client.get(detail["download_url"]).content))
    roots = {n.split("/")[1] for n in archive.namelist()}
    assert len(roots) == 2


def test_integration_schema_and_payload_preview(client: Any, generated: dict[str, Any]) -> None:
    schema = client.get("/api/integration/payload-schema").json()
    assert schema["schema_version"] == "1.0" and "properties" in schema["json_schema"]
    payload = client.get(
        f"/api/integration/resources/{generated['resource_id']}/payload", params={"statuses": "all"}
    ).json()
    assert payload["resource_id"] == generated["resource_id"] and len(payload["mcqs"]) == 3
