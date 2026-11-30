"""Resource package builder.

<package-root>/
  README.txt            what the package contains, licensing/attribution notice
  manifest.json         every file with size and sha256
  metadata.json         resource metadata, taxonomy, processing summary
  payload.json          integration payload (schema_version 1.0)
  original/             original upload (byte-identical)
  optimized/            optimized delivery files (when produced)
  extracted/            pages.json, text-raw.txt, text-cleaned.txt, text.md
  ocr/                  ocr-pages.json (engine, confidence per page)
  structure/            outline.json
  learning-content/     markdown per item + learning-content.json (+ PDF)
  knowledge/            definitions.json, formulas.json, concepts.json
  mcqs/                 mcqs.json, mcqs.csv, mcqs.xlsx, mcqs.md (+ PDF)
  flashcards/           flashcards.json, flashcards.csv
  sources/references.json  source page references for every generated item
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.ids import short_id
from app.core.timeutil import utcnow
from app.exports import formats
from app.exports.collect import (
    ResourceBundle,
    content_dict,
    flashcard_dict,
    knowledge_dict,
    mcq_dict,
    page_dicts,
)
from app.exports.payload import SCHEMA_VERSION, ResourcePayloadV1
from app.storage import get_storage

DEFAULT_INCLUDE = [
    "original",
    "optimized",
    "text",
    "ocr",
    "structure",
    "content",
    "knowledge",
    "mcqs",
    "flashcards",
]
NOTICE = """This package was exported from the Taleem Ka Safar Content Intelligence Studio.

* original/ contains the uploaded file exactly as received.
* Generated learning content, MCQs and flashcards are included only with the review
  statuses selected at export time (see payload.json -> review_filter).
* Uploading a document does not grant permission to redistribute it. Confirm you hold the
  rights to the original material before publishing any part of this package. Keep the
  attribution listed in metadata.json with any published derivative.
"""


def slugify(value: str, max_length: int = 60) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:max_length].strip("-") or "resource"


def safe_filename(name: str) -> str:
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", name).strip(" .")
    return name[:180] or "file"


@dataclass
class PackageWriter:
    archive: zipfile.ZipFile
    root: str
    manifest: list[dict[str, Any]] = field(default_factory=list)

    def add_bytes(self, path: str, data: bytes) -> str:
        arcname = f"{self.root}/{path}"
        self.archive.writestr(arcname, data)
        self.manifest.append(
            {"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        )
        return path

    def add_file(self, path: str, source: Path, sha256: str | None) -> str:
        arcname = f"{self.root}/{path}"
        self.archive.write(source, arcname)
        if sha256 is None:
            digest = hashlib.sha256()
            with source.open("rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
            sha256 = digest.hexdigest()
        self.manifest.append({"path": path, "size": source.stat().st_size, "sha256": sha256})
        return path


def write_resource(
    writer: PackageWriter,
    bundle: ResourceBundle,
    *,
    include: list[str],
    status_filter: str,
    mcq_formats: list[str],
    content_formats: list[str],
) -> dict[str, int]:
    resource = bundle.resource
    titles = bundle.section_titles
    storage = get_storage()
    counts: dict[str, int] = {}
    file_refs: list[dict[str, Any]] = []

    role_dirs = {
        "original": "original",
        "optimized": "optimized",
        "variant": "optimized",
        "preview_pdf": "optimized",
    }
    for stored in bundle.files:
        if stored.role == "original" and "original" not in include:
            continue
        if stored.role != "original" and "optimized" not in include:
            continue
        name = (
            resource.original_filename
            if stored.role == "original"
            else (stored.download_name or stored.storage_key.rsplit("/", 1)[-1])
        )
        path = f"{role_dirs[stored.role]}/{safe_filename(name)}"
        with storage.local_path(stored.storage_key) as local:
            writer.add_file(path, local, stored.sha256)
        file_refs.append(
            {"role": stored.role, "path": path, "mime_type": stored.mime_type, "size_bytes": stored.size_bytes,
             "sha256": stored.sha256, "width": stored.width, "height": stored.height}
        )  # fmt: skip
        counts["files"] = counts.get("files", 0) + 1

    pages = page_dicts(bundle.pages)
    text_path = None
    if "text" in include and pages:
        text_path = writer.add_bytes("extracted/pages.json", formats.to_json(pages))
        writer.add_bytes(
            "extracted/text-raw.txt", formats.text_plain(pages, "raw_text").encode("utf-8")
        )
        writer.add_bytes(
            "extracted/text-cleaned.txt", formats.text_plain(pages, "text").encode("utf-8")
        )
        writer.add_bytes(
            "extracted/text.md", formats.text_markdown(resource.title, pages).encode("utf-8")
        )
        counts["pages"] = len(pages)
    if "ocr" in include:
        ocr_pages = [
            {"page_number": p.page_number, "ocr_status": p.ocr_status, "confidence": p.ocr_confidence,
             "engine": p.ocr_engine, "extraction_method": p.extraction_method, "text": p.raw_text}
            for p in bundle.pages
            if p.extraction_method == "ocr" or p.ocr_status not in {"not_needed", "pending"}
        ]  # fmt: skip
        if ocr_pages:
            writer.add_bytes("ocr/ocr-pages.json", formats.to_json(ocr_pages))
            counts["ocr_pages"] = len(ocr_pages)
    sections = [
        {"id": s.id, "title": s.title, "kind": s.kind, "level": s.level, "start_page": s.start_page,
         "end_page": s.end_page, "parent_id": s.parent_id, "source": s.source}
        for s in bundle.sections
    ]  # fmt: skip
    if "structure" in include and sections:
        writer.add_bytes("structure/outline.json", formats.to_json(sections))

    content = [content_dict(g, titles) for g in bundle.content] if "content" in include else []
    knowledge = (
        [knowledge_dict(k, titles) for k in bundle.knowledge] if "knowledge" in include else []
    )
    mcqs = [mcq_dict(m, titles) for m in bundle.mcqs] if "mcqs" in include else []
    cards = (
        [flashcard_dict(c, titles) for c in bundle.flashcards] if "flashcards" in include else []
    )

    if content:
        writer.add_bytes("learning-content/learning-content.json", formats.to_json(content))
        for i, item in enumerate(content, start=1):
            if "md" in content_formats:
                writer.add_bytes(
                    f"learning-content/{i:03d}-{slugify(item['title'], 50)}.md",
                    item["markdown"].encode("utf-8"),
                )
        if "pdf" in content_formats:
            writer.add_bytes(
                "learning-content/learning-content.pdf",
                formats.content_pdf(content, resource.title),
            )
        counts["learning_content"] = len(content)
    if knowledge:
        groups = {"definitions": ["definition"], "formulas": ["formula"]}
        for name, kinds in groups.items():
            subset = [k for k in knowledge if k["kind"] in kinds]
            if subset:
                writer.add_bytes(f"knowledge/{name}.json", formats.to_json(subset))
        others = [k for k in knowledge if k["kind"] not in {"definition", "formula"}]
        if others:
            writer.add_bytes("knowledge/concepts.json", formats.to_json(others))
        counts["knowledge"] = len(knowledge)
    if mcqs:
        if "json" in mcq_formats:
            writer.add_bytes("mcqs/mcqs.json", formats.to_json(mcqs))
        if "csv" in mcq_formats:
            writer.add_bytes("mcqs/mcqs.csv", formats.mcqs_csv(mcqs))
        if "xlsx" in mcq_formats:
            writer.add_bytes("mcqs/mcqs.xlsx", formats.mcqs_xlsx(mcqs))
        if "md" in mcq_formats:
            writer.add_bytes(
                "mcqs/mcqs.md", formats.mcqs_markdown(mcqs, resource.title).encode("utf-8")
            )
        if "pdf" in mcq_formats:
            writer.add_bytes("mcqs/mcqs.pdf", formats.mcqs_pdf(mcqs, f"{resource.title}: MCQs"))
        counts["mcqs"] = len(mcqs)
    if cards:
        writer.add_bytes("flashcards/flashcards.json", formats.to_json(cards))
        writer.add_bytes("flashcards/flashcards.csv", formats.flashcards_csv(cards))
        counts["flashcards"] = len(cards)

    references = [
        {"type": kind, "id": item["id"], "pages": item["source"]["pages"], "quote": item["source"]["quote"],
         "section": item["source"]["section"], "grounding": item["source"]["grounding"]}
        for kind, items in (("learning_content", content), ("knowledge", knowledge), ("mcq", mcqs), ("flashcard", cards))
        for item in items
    ]  # fmt: skip
    if references:
        writer.add_bytes("sources/references.json", formats.to_json(references))

    attribution = list((resource.inspection or {}).get("attribution") or [])
    metadata = {
        "resource_id": resource.id,
        "title": resource.title,
        "description": resource.description,
        "original_filename": resource.original_filename,
        "file_kind": resource.file_kind,
        "mime_type": resource.mime_type,
        "size_bytes": resource.size_bytes,
        "sha256": resource.sha256,
        "page_count": resource.page_count,
        "language": resource.language,
        "processing_status": resource.processing_status,
        "text_status": resource.text_status,
        "ocr_status": resource.ocr_status,
        "uploaded_at": resource.created_at.isoformat(),
        "document_metadata": resource.doc_metadata,
        "inspection": {k: v for k, v in (resource.inspection or {}).items() if k != "outline"},
        "attribution": attribution,
    }
    writer.add_bytes("metadata.json", formats.to_json(metadata))
    payload = ResourcePayloadV1.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "resource_id": resource.id,
            "title": resource.title,
            "description": resource.description,
            "language": resource.language,
            "page_count": resource.page_count,
            "file_kind": resource.file_kind,
            "taxonomy": {
                "class_name": resource.class_level.name if resource.class_level else None,
                "subject": resource.subject.name if resource.subject else None,
                "chapter": resource.chapter.title if resource.chapter else None,
                "chapter_number": resource.chapter.number if resource.chapter else None,
                "topics": [t.title for t in resource.topics],
                "tags": [t.name for t in resource.tags],
                "resource_type": resource.resource_type.name if resource.resource_type else None,
            },
            "files": file_refs,
            "text_path": text_path,
            "sections": sections,
            "learning_content": content,
            "knowledge": knowledge,
            "mcqs": mcqs,
            "flashcards": cards,
            "attribution": attribution,
            "review_filter": status_filter,
            "exported_at": utcnow().isoformat(),
        }
    )
    writer.add_bytes("payload.json", payload.model_dump_json(indent=2).encode("utf-8"))
    writer.add_bytes("README.txt", NOTICE.encode("utf-8"))
    return counts


def package_root(title: str, resource_id: str) -> str:
    return f"taleem-{slugify(title, 50)}-{short_id(resource_id)}"


def finish_manifest(writer: PackageWriter, extra: dict[str, Any]) -> None:
    manifest = {
        "package_format": "taleem-resource-package",
        "package_version": SCHEMA_VERSION,
        "created_at": utcnow().isoformat(),
        **extra,
        "files": sorted(writer.manifest, key=lambda f: f["path"]),
    }
    writer.archive.writestr(f"{writer.root}/manifest.json", formats.to_json(manifest))
