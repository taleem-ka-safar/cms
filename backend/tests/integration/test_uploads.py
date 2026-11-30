from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.integration.conftest import run_jobs, upload_file


def test_chunked_upload_creates_resource_and_job(client: Any, docs: Any) -> None:
    pdf = docs.make_text_pdf()
    result = upload_file(client, pdf)
    assert result["status_code"] == 200, result
    assert result["outcome"] == "created"
    resource = result["resource"]
    assert resource["file_kind"] == "pdf"
    assert resource["processing_status"] == "queued"
    jobs = client.get("/api/jobs", params={"resource_id": resource["id"]}).json()
    assert jobs["total"] == 1
    stages = [s["name"] for s in jobs["items"][0]["stages"]]
    assert stages[:2] == ["validate", "inspect"] and "ocr" in stages and "structure" in stages


def test_multi_chunk_upload_and_resume_state(
    client: Any, docs: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    jpeg = docs.make_photo_jpeg()
    data = jpeg.read_bytes()
    created = client.post(
        "/api/uploads", json={"filename": jpeg.name, "size_bytes": len(data)}
    ).json()
    size = created["chunk_size"]
    assert created["total_chunks"] == -(-len(data) // size)
    # Send only the first chunk, then inspect resumable state.
    client.put(f"/api/uploads/{created['id']}/chunks/0", content=data[:size])
    state = client.get(f"/api/uploads/{created['id']}").json()
    assert state["received_chunks"] == [0]
    if created["total_chunks"] > 1:
        incomplete = client.post(f"/api/uploads/{created['id']}/complete", json={})
        assert incomplete.status_code == 422
        assert incomplete.json()["error"]["code"] == "incomplete_upload"


def test_chunk_size_validation(client: Any) -> None:
    created = client.post("/api/uploads", json={"filename": "a.png", "size_bytes": 10}).json()
    response = client.put(f"/api/uploads/{created['id']}/chunks/0", content=b"12345")
    assert response.status_code == 422
    response = client.put(f"/api/uploads/{created['id']}/chunks/3", content=b"1234567890")
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("filename", "size", "code", "status"),
    [
        ("notes.txt", 10, "unsupported_type", 422),
        ("legacy.doc", 10, "unsupported_type", 422),
        ("empty.pdf", 0, "empty_file", 422),
        ("huge.pdf", 10 * 1024 * 1024 * 1024, "payload_too_large", 413),
    ],
)
def test_upload_rejections(client: Any, filename: str, size: int, code: str, status: int) -> None:
    response = client.post("/api/uploads", json={"filename": filename, "size_bytes": size})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_content_mismatch_rejected_with_message(client: Any, tmp_path: Path, docs: Any) -> None:
    png = docs.make_diagram_png()
    fake = tmp_path / "actually-png.pdf"
    fake.write_bytes(png.read_bytes())
    result = upload_file(client, fake)
    assert result["status_code"] == 422
    assert result["error"]["code"] == "extension_mismatch"
    assert "PNG" in result["error"]["message"]


def test_exact_duplicate_detection_and_resolution(client: Any, docs: Any) -> None:
    pdf = docs.make_text_pdf()
    first = upload_file(client, pdf)
    assert first["outcome"] == "created"
    second = upload_file(client, pdf)
    assert second["outcome"] == "duplicate"
    assert second["upload"]["duplicate_kind"] == "exact"
    assert second["duplicate"]["id"] == first["resource_id"]
    upload_id = second["upload"]["id"]
    linked = client.post(
        f"/api/uploads/{upload_id}/resolve", json={"duplicate_action": "link"}
    ).json()
    assert linked["outcome"] == "linked" and linked["resource_id"] == first["resource_id"]
    assert client.get("/api/resources").json()["total"] == 1

    third = upload_file(client, pdf, duplicate_action="keep_both")
    assert third["outcome"] == "created" and third["resource_id"] != first["resource_id"]
    # Both resources share one immutable content-addressed original.
    a = client.get(f"/api/resources/{first['resource_id']}").json()["files"]["original"]
    b = client.get(f"/api/resources/{third['resource_id']}").json()["files"]["original"]
    assert a["sha256"] == b["sha256"]

    skipped = upload_file(client, pdf, duplicate_action="skip")
    assert skipped["outcome"] == "skipped"
    assert client.get("/api/resources").json()["total"] == 2


def test_same_name_replace_requires_confirmation(client: Any, docs: Any, tmp_path: Path) -> None:
    v1 = docs.make_text_pdf("handout.pdf")
    created = upload_file(client, v1)
    run_jobs()
    v2_dir = tmp_path / "v2"
    v2_dir.mkdir()
    from tests.integration.documents import make_photo_pdf

    v2 = make_photo_pdf(v2_dir, "handout.pdf")
    pending = upload_file(client, v2)
    assert pending["outcome"] == "duplicate" and pending["upload"]["duplicate_kind"] == "same_name"
    upload_id = pending["upload"]["id"]
    refused = client.post(f"/api/uploads/{upload_id}/resolve", json={"duplicate_action": "replace"})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "confirmation_required"
    replaced = client.post(
        f"/api/uploads/{upload_id}/resolve",
        json={"duplicate_action": "replace", "confirm_replace": True},
    ).json()
    assert replaced["outcome"] == "replaced" and replaced["resource_id"] == created["resource_id"]
    history = client.get(f"/api/resources/{created['resource_id']}/history").json()
    originals = [f for f in history["files"] if f["role"] == "original"]
    assert len(originals) == 2  # the previous original is retained
    assert sorted(f["version"] for f in originals) == [1, 2]
    assert sum(1 for f in originals if f["is_current"]) == 1


def test_cancel_upload(client: Any) -> None:
    created = client.post("/api/uploads", json={"filename": "a.png", "size_bytes": 10}).json()
    cancelled = client.delete(f"/api/uploads/{created['id']}").json()
    assert cancelled["status"] == "cancelled"
    assert (
        client.put(f"/api/uploads/{created['id']}/chunks/0", content=b"1234567890").status_code
        == 409
    )


def test_batch_and_folder_paths(client: Any, docs: Any) -> None:
    batch = client.post(
        "/api/batches",
        json={"name": "Physics folder", "expected_files": 2, "options": {"pdf_profile": "web"}},
    ).json()
    upload_file(
        client,
        docs.make_text_pdf("ch1.pdf"),
        batch_id=batch["id"],
        relative_path="Physics/Grade 11/ch1.pdf",
    )
    upload_file(
        client,
        docs.make_diagram_png(),
        batch_id=batch["id"],
        relative_path="Physics/Grade 11/figures/vector-diagram.png",
    )
    detail = client.get(f"/api/batches/{batch['id']}").json()
    assert detail["stats"]["resources"] == 2
    paths = sorted(r["relative_path"] for r in detail["resources"])
    assert paths == ["Physics/Grade 11", "Physics/Grade 11/figures"]
    pdf = next(r for r in detail["resources"] if r["file_kind"] == "pdf")
    assert (
        client.get(f"/api/resources/{pdf['id']}").json()["processing_options"]["pdf_profile"]
        == "web"
    )
