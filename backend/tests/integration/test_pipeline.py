from __future__ import annotations

import hashlib
import shutil
from typing import Any

import pytest

from tests.integration.conftest import run_jobs, upload_file

needs_tesseract = pytest.mark.skipif(
    shutil.which("tesseract") is None, reason="tesseract not installed"
)


def _process(client: Any, path: Any, **kwargs: Any) -> dict[str, Any]:
    result = upload_file(client, path, **kwargs)
    assert result["outcome"] == "created", result
    run_jobs()
    return client.get(f"/api/resources/{result['resource_id']}").json()


def _job(client: Any, resource_id: str) -> dict[str, Any]:
    jobs = client.get("/api/jobs", params={"resource_id": resource_id}).json()["items"]
    return client.get(f"/api/jobs/{jobs[0]['id']}").json()


def test_text_pdf_full_pipeline(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_text_pdf())
    assert resource["processing_status"] in {"processed", "partial"}, _job(client, resource["id"])
    assert resource["page_count"] == 4
    assert resource["text_status"] == "extracted"
    assert resource["ocr_status"] == "not_needed"
    assert resource["language"] == "en"
    assert resource["inspection"]["document_type"] == "text"
    assert resource["files"]["thumbnail"] is not None
    job = _job(client, resource["id"])
    assert job["status"] == "completed"
    assert {s["status"] for s in job["stages"]} <= {"completed", "skipped"}

    pages = client.get(f"/api/resources/{resource['id']}/pages").json()["items"]
    assert [p["extraction_method"] for p in pages] == ["text_layer"] * 4
    page = client.get(f"/api/resources/{resource['id']}/pages/4").json()
    assert "sqrt(Ax^2 + Ay^2)" in page["raw_text"]
    assert page["raw_text"] != page["cleaned_text"]
    assert "PHYSICS GRADE 11" not in page["cleaned_text"]  # running header removed

    sections = client.get(f"/api/resources/{resource['id']}/sections").json()["items"]
    titles = [s["title"] for s in sections]
    assert "Chapter 1: Measurements" in titles and "Chapter 2: Vectors" in titles
    vectors = next(s for s in sections if s["title"] == "Chapter 2: Vectors")
    assert (vectors["start_page"], vectors["end_page"]) == (3, 4)
    assert any(
        s["title"] == "2.2 Vector Addition" and s["parent_id"] == vectors["id"] for s in sections
    )

    suggestions = resource["suggestions"]["heuristic"]
    assert suggestions["subject"]["value"] == "Physics"
    assert suggestions["subject"].get("match_id")
    assert suggestions["class"]["value"] == "Grade 11"

    hits = client.get("/api/resources", params={"q": "resultant"}).json()
    assert hits["total"] == 1
    assert hits["items"][0]["matches"][0]["page"] == 4
    inside = client.get(
        f"/api/resources/{resource['id']}/search", params={"q": "head to tail"}
    ).json()["items"]
    assert inside and inside[0]["page"] == 4

    image = client.get(f"/api/resources/{resource['id']}/pages/1/image", params={"width": 640})
    assert image.status_code == 200 and image.headers["content-type"] == "image/webp"


def test_outline_used_for_structure(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_text_pdf(with_outline=True))
    sections = client.get(f"/api/resources/{resource['id']}/sections").json()["items"]
    assert {s["source"] for s in sections} == {"pdf_outline"}
    assert len(sections) == 6


def test_original_preserved_byte_identical(client: Any, docs: Any) -> None:
    pdf = docs.make_photo_pdf()
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    resource = _process(client, pdf)
    original = resource["files"]["original"]
    data = client.get(original["url"], params={"disposition": "attachment"}).content
    assert hashlib.sha256(data).hexdigest() == digest == resource["sha256"]


def test_pdf_optimization_reduces_size_and_verifies(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_photo_pdf())
    run = resource["optimization_runs"][0]
    assert run["status"] == "succeeded", run
    assert run["output_size"] < run["original_size"]
    assert run["saved_percent"] > 20
    assert run["verification"]["passed"] is True
    assert run["verification"]["text_similarity_min"] >= 0.98
    optimized = resource["files"]["optimized"]
    assert optimized["size_bytes"] == run["output_size"]
    pdf_bytes = client.get(optimized["url"]).content
    assert pdf_bytes.startswith(b"%PDF")
    compare = client.get(
        f"/api/resources/{resource['id']}/pages/1/image",
        params={"source": "optimized", "width": 640},
    )
    assert compare.status_code == 200


def test_text_only_pdf_never_reported_as_optimized_when_not_smaller(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_text_pdf())
    run = resource["optimization_runs"][0]
    assert run["status"] in {"succeeded", "no_gain"}
    if run["status"] == "no_gain":
        assert resource["files"]["optimized"] is None
    else:
        assert run["output_size"] < run["original_size"]


def test_original_profile_skips_optimization(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_photo_pdf(), options={"pdf_profile": "original"})
    assert resource["files"]["optimized"] is None
    job = _job(client, resource["id"])
    optimize = next(s for s in job["stages"] if s["name"] == "optimize")
    assert optimize["status"] == "skipped"


@needs_tesseract
def test_scanned_pdf_ocr(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_scanned_pdf())
    assert resource["inspection"]["document_type"] == "scanned"
    assert resource["ocr_status"] in {"completed", "low_confidence"}
    page = client.get(f"/api/resources/{resource['id']}/pages/1").json()
    assert page["extraction_method"] == "ocr"
    assert "photosynthesis" in page["best_text"].lower()
    assert page["ocr_confidence"] and page["ocr_confidence"] > 60
    words = client.get(f"/api/resources/{resource['id']}/pages/1/ocr-words").json()
    assert words["available"] and len(words["words"]) > 20


@needs_tesseract
def test_rotated_scan_orientation_corrected(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_scanned_pdf("rotated.pdf", rotate=90))
    page = client.get(f"/api/resources/{resource['id']}/pages/1").json()
    assert "chlorophyll" in page["best_text"].lower(), page["extractions"][0]["settings"]


@needs_tesseract
def test_noisy_scan_still_recognized(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_scanned_pdf("noisy.pdf", noise=True))
    page = client.get(f"/api/resources/{resource['id']}/pages/1").json()
    assert "glucose" in page["best_text"].lower()
    assert page["extractions"][0]["settings"]["attempts"]


@needs_tesseract
def test_ocr_rerun_keeps_history_and_selection(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_scanned_pdf())
    job = client.post(
        f"/api/resources/{resource['id']}/reprocess",
        json={"mode": "ocr", "pages": [1], "ocr": {"page_segmentation_mode": 6}},
    )
    assert job.status_code == 202
    run_jobs()
    page = client.get(f"/api/resources/{resource['id']}/pages/1").json()
    ocr_runs = [e for e in page["extractions"] if e["method"] == "ocr"]
    assert len(ocr_runs) == 2
    assert sum(1 for e in page["extractions"] if e["is_selected"]) == 1
    older = ocr_runs[-1]
    selected = client.post(
        f"/api/resources/{resource['id']}/pages/1/select-extraction",
        json={"extraction_id": older["id"]},
    ).json()
    assert next(e for e in selected["extractions"] if e["id"] == older["id"])["is_selected"]


@needs_tesseract
def test_image_ocr_and_lossless_diagram(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_diagram_png())
    run = resource["optimization_runs"][0]
    assert run["stats"]["content"]["kind"] == "graphic"
    if run["status"] == "succeeded":
        assert resource["files"]["optimized"]["mime_type"] == "image/webp"
    page = client.get(f"/api/resources/{resource['id']}/pages/1").json()
    assert page["unit"] == "image"
    assert page["ocr_status"] in {"completed", "low_confidence"}


def test_photo_jpeg_optimized_with_dimensions(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_photo_jpeg())
    run = resource["optimization_runs"][0]
    assert run["status"] == "succeeded", run
    assert run["stats"]["content"]["kind"] == "photo"
    assert run["output_size"] < run["original_size"]
    optimized = resource["files"]["optimized"]
    assert optimized["width"] <= 2400 and optimized["mime_type"] == "image/webp"


def test_webp_upload(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_webp())
    assert resource["file_kind"] == "image" and resource["processing_status"] in {
        "processed",
        "partial",
    }


def test_docx_extraction_and_structure(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_docx())
    assert resource["processing_status"] in {"processed", "partial"}, _job(client, resource["id"])
    assert resource["doc_metadata"]["office"]["core"]["title"] == "Chemistry Notes (test)"
    pages = client.get(f"/api/resources/{resource['id']}/pages").json()["items"]
    assert pages[0]["extraction_method"] == "docx"
    page = client.get(f"/api/resources/{resource['id']}/pages/1").json()
    assert "| Particle | Charge | Mass |" in page["raw_text"]
    sections = client.get(f"/api/resources/{resource['id']}/sections").json()["items"]
    titles = [s["title"] for s in sections]
    assert "Atomic Structure" in titles and "Chemical Bonding" in titles
    assert {s["source"] for s in sections} == {"document_styles"}


def test_pptx_slides(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_pptx())
    pages = client.get(f"/api/resources/{resource['id']}/pages").json()["items"]
    assert len(pages) == 4 and {p["unit"] for p in pages} == {"slide"}
    slide = client.get(f"/api/resources/{resource['id']}/pages/2").json()
    assert "Speaker notes" in slide["raw_text"] and "basic unit of life" in slide["raw_text"]
    table = client.get(f"/api/resources/{resource['id']}/pages/4").json()
    assert "Ribosome" in table["raw_text"]


def test_encrypted_pdf_fails_with_clear_message(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_encrypted_pdf())
    assert resource["processing_status"] == "failed"
    assert "password" in (resource["last_error"] or "").lower()
    job = _job(client, resource["id"])
    assert job["status"] == "failed" and job["attempts"] == 1  # permanent errors are not retried


def test_corrupted_pdf_fails_and_batch_continues(client: Any, docs: Any) -> None:
    batch = client.post("/api/batches", json={"name": "mixed", "expected_files": 2}).json()
    broken = upload_file(client, docs.make_corrupted_pdf(), batch_id=batch["id"])
    good = upload_file(client, docs.make_text_pdf(), batch_id=batch["id"])
    run_jobs()
    assert (
        client.get(f"/api/resources/{broken['resource_id']}").json()["processing_status"]
        == "failed"
    )
    assert client.get(f"/api/resources/{good['resource_id']}").json()["processing_status"] in {
        "processed",
        "partial",
    }
    stats = client.get(f"/api/batches/{batch['id']}").json()["stats"]
    assert stats["failed"] == 1 and stats["completed"] == 1


def test_retry_failed_job(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_corrupted_pdf())
    job = _job(client, resource["id"])
    retried = client.post(f"/api/jobs/{job['id']}/retry", json={"mode": "failed"}).json()
    assert retried["status"] == "queued" and retried["retry_count"] == 1
    run_jobs()
    again = client.get(f"/api/jobs/{job['id']}").json()
    assert again["status"] == "failed"


def test_cancel_queued_job(client: Any, docs: Any) -> None:
    result = upload_file(client, docs.make_text_pdf())
    job = client.get("/api/jobs", params={"resource_id": result["resource_id"]}).json()["items"][0]
    cancelled = client.post(f"/api/jobs/{job['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    assert run_jobs() == 0
    assert (
        client.get(f"/api/resources/{result['resource_id']}").json()["processing_status"]
        == "cancelled"
    )


def test_worker_crash_resumes_after_lease_expiry(client: Any, docs: Any) -> None:
    from datetime import timedelta

    from app.core.timeutil import utcnow
    from app.db.models import Job
    from app.db.session import session_scope
    from app.jobs.queue import claim_next, requeue_expired

    result = upload_file(client, docs.make_text_pdf())
    job_id = claim_next("crashed-worker")
    assert job_id is not None
    with session_scope() as db:  # simulate: first stage done, then the worker died
        job = db.get(Job, job_id)
        assert job is not None
        job.stages[0].status = "completed"
        job.stages[1].status = "running"
        job.lease_expires_at = utcnow() - timedelta(seconds=5)
    with session_scope() as db:
        assert requeue_expired(db) == [job_id]
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.status == "queued" and job.stages[1].status == "pending"
    run_jobs()
    final = client.get(f"/api/jobs/{job_id}").json()
    assert final["status"] == "completed"
    assert final["attempts"] == 2
    resource = client.get(f"/api/resources/{result['resource_id']}").json()
    assert resource["processing_status"] in {"processed", "partial"}


def test_page_correction_layer(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_text_pdf())
    url = f"/api/resources/{resource['id']}/pages/3/text"
    corrected = client.put(
        url, json={"corrected_text": "Corrected text about vectors and the quark gluon plasma."}
    ).json()
    assert (
        corrected["corrected_text"].startswith("Corrected")
        and corrected["raw_text"] != corrected["corrected_text"]
    )
    assert client.get("/api/resources", params={"q": "gluon"}).json()["total"] == 1
    cleared = client.put(url, json={"corrected_text": None}).json()
    assert cleared["corrected_text"] is None and cleared["best_text"] == cleared["cleaned_text"]


def test_text_downloads(client: Any, docs: Any) -> None:
    resource = _process(client, docs.make_text_pdf())
    txt = client.get(
        f"/api/resources/{resource['id']}/text", params={"format": "txt", "layer": "raw"}
    )
    assert txt.status_code == 200 and "===== Page 1 =====" in txt.text
    md = client.get(f"/api/resources/{resource['id']}/text", params={"format": "md"})
    assert md.text.startswith("# ")
    data = client.get(f"/api/resources/{resource['id']}/text", params={"format": "json"}).json()
    assert len(data["pages"]) == 4


def test_library_filters_and_bulk(client: Any, docs: Any) -> None:
    pdf = _process(client, docs.make_text_pdf())
    image = _process(client, docs.make_photo_jpeg())
    assert client.get("/api/resources", params={"file_kind": "image"}).json()["total"] == 1
    tag = client.post("/api/taxonomy/tags", json={"name": "Revision"}).json()
    physics = next(
        s for s in client.get("/api/taxonomy/subjects").json()["items"] if s["name"] == "Physics"
    )
    bulk = client.post(
        "/api/resources/bulk",
        json={
            "resource_ids": [pdf["id"], image["id"]],
            "action": "add_tags",
            "tag_ids": [tag["id"]],
        },
    ).json()
    assert bulk["updated"] == 2
    client.post(
        "/api/resources/bulk",
        json={"resource_ids": [pdf["id"]], "action": "classify", "subject_id": physics["id"]},
    )
    assert client.get("/api/resources", params={"tag_id": tag["id"]}).json()["total"] == 2
    assert client.get("/api/resources", params={"subject_id": physics["id"]}).json()["total"] == 1
    assert client.get("/api/resources", params={"unclassified": True}).json()["total"] == 1
    client.post("/api/resources/bulk", json={"resource_ids": [image["id"]], "action": "archive"})
    assert client.get("/api/resources").json()["total"] == 1
    assert client.get("/api/resources", params={"archived": "true"}).json()["total"] == 1
    sorted_titles = [
        r["title"]
        for r in client.get("/api/resources", params={"sort": "title", "archived": "all"}).json()[
            "items"
        ]
    ]
    assert sorted_titles == sorted(sorted_titles, key=str.lower)


def test_dashboard_reflects_real_data(client: Any, docs: Any) -> None:
    empty = client.get("/api/dashboard").json()
    assert empty["resources"]["total"] == 0 and empty["recent_resources"] == []
    _process(client, docs.make_photo_pdf())
    data = client.get("/api/dashboard").json()
    assert data["resources"]["total"] == 1
    assert data["storage"]["original_bytes"] > 0
    assert data["storage"]["saved_bytes"] > 0
    assert data["jobs"]["completed"] >= 1
    assert sum(d["uploaded"] for d in data["activity_series"]) == 1
    info = client.get("/api/system/info").json()
    assert info["pdf_engine"] and "ocr" in info
