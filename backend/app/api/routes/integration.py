from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter

from app.api.deps import DB
from app.exports.payload import SCHEMA_VERSION, ResourcePayloadV1

router = APIRouter(prefix="/api/integration", tags=["integration"])


@router.get("/payload-schema")
def payload_schema() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "json_schema": ResourcePayloadV1.model_json_schema()}


@router.get("/resources/{resource_id}/payload")
def resource_payload(
    resource_id: str, db: DB, statuses: Literal["approved", "reviewable", "all"] = "approved"
) -> dict[str, Any]:
    """Preview of the integration payload (file paths refer to the export package layout)."""
    import io
    import json
    import zipfile

    from app.exports.collect import collect
    from app.exports.package import PackageWriter, write_resource

    bundle = collect(db, resource_id, status_filter=statuses)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        writer = PackageWriter(archive=archive, root="preview")
        write_resource(
            writer, bundle, include=["text", "structure", "content", "knowledge", "mcqs", "flashcards"],
            status_filter=statuses, mcq_formats=["json"], content_formats=[],
        )  # fmt: skip
        payload = json.loads(archive.read("preview/payload.json"))
    return payload
