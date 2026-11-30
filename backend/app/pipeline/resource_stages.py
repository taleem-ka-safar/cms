"""Resource processing stages: validate -> inspect -> previews -> optimize -> extract text
-> OCR -> normalize -> structure -> classify -> index.

Every stage persists its own output, so a resumed job skips completed stages and
re-running a stage is idempotent. Heavy work happens outside database transactions.
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import PermanentError
from app.core.ids import new_id
from app.core.timeutil import utcnow
from app.db.enums import (
    ExtractionMethod,
    FileKind,
    FileRole,
    OcrStatus,
    PageClassification,
    ProcessingStatus,
    SectionSource,
    TextStatus,
)
from app.db.models import (
    DocumentPage,
    DocumentSection,
    OptimizationRun,
    PageExtraction,
    Resource,
    StoredFile,
)
from app.pipeline.context import StageContext, StageResult
from app.processing.classify import suggest_all
from app.processing.detect import DetectionError, detect_file
from app.processing.text.language import detect_language
from app.processing.text.normalize import clean_document, word_count
from app.processing.text.structure import (
    LayoutLine,
    OutlineEntry,
    PageLayout,
    detect_sections,
    layout_from_plain_text,
)
from app.schemas.settings import OcrSettings, ProcessingSettings
from app.services import activity, search
from app.services.files import record_file, store_bytes
from app.services.settings_store import processing_settings
from app.services.taxonomy_match import match_suggestions
from app.storage import get_storage, keys

PAGE_BATCH = 10


# ------------------------------------------------------------------ helpers


@dataclass
class ResolvedOptions:
    processing: ProcessingSettings
    pdf_profile: str
    image_profile: str
    ocr: OcrSettings


def resolve_options(db: Session, resource: Resource) -> ResolvedOptions:
    processing = processing_settings(db)
    opts = resource.processing_options or {}
    ocr_updates: dict[str, Any] = {}
    if opts.get("ocr_mode") in {"auto", "force", "off"}:
        ocr_updates["mode"] = opts["ocr_mode"]
    if opts.get("ocr_languages"):
        ocr_updates["languages"] = str(opts["ocr_languages"])
    return ResolvedOptions(
        processing=processing,
        pdf_profile=str(opts.get("pdf_profile") or processing.default_pdf_profile),
        image_profile=str(opts.get("image_profile") or processing.default_image_profile),
        ocr=processing.ocr.model_copy(update=ocr_updates),
    )


def _load(ctx: StageContext) -> tuple[Resource, str, ResolvedOptions]:
    with ctx.db() as db:
        resource = db.get(Resource, ctx.rid)
        if resource is None:
            raise PermanentError("The resource no longer exists.")
        original = (
            db.get(StoredFile, resource.original_file_id) if resource.original_file_id else None
        )
        if original is None:
            raise PermanentError("The original file record is missing.")
        options = resolve_options(db, resource)
        db.expunge(resource)
        return resource, original.storage_key, options


@contextmanager
def original_path(key: str) -> Iterator[Path]:
    with get_storage().local_path(key) as path:
        yield path


def _pages(db: Session, resource_id: str) -> list[DocumentPage]:
    return list(
        db.scalars(
            select(DocumentPage)
            .where(DocumentPage.resource_id == resource_id)
            .order_by(DocumentPage.page_number)
        )
    )


def _write_layout(
    db: Session, resource_id: str, name: str, pages: dict[int, list[LayoutLine]]
) -> None:
    payload = {
        "version": 1,
        "pages": {
            str(n): [[ln.text, ln.size, ln.bold, ln.y_ratio, ln.style_level] for ln in lines]
            for n, lines in pages.items()
        },
    }
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    store_bytes(
        db,
        keys.layout_key(resource_id, name),
        data,
        role=FileRole.LAYOUT_DATA,
        mime_type="application/json",
        resource_id=resource_id,
        variant=name,
    )


def _read_layout(resource_id: str, name: str) -> dict[int, list[LayoutLine]]:
    storage = get_storage()
    key = keys.layout_key(resource_id, name)
    if not storage.exists(key):
        return {}
    payload = json.loads(storage.read_bytes(key))
    return {
        int(n): [
            LayoutLine(text=r[0], size=r[1], bold=bool(r[2]), y_ratio=r[3], style_level=r[4])
            for r in rows
        ]
        for n, rows in payload.get("pages", {}).items()
    }


def _ocr_layout(page_number: int, words_payload: dict[str, Any]) -> PageLayout:
    """Lines from OCR word boxes; median word height stands in for font size."""
    height = float(words_payload.get("image_height") or 1)
    grouped: dict[tuple[int, int, int], list[list[Any]]] = {}
    for word in words_payload.get("words", []):
        grouped.setdefault((word[6], word[7], word[8]), []).append(word)
    lines: list[LayoutLine] = []
    for _key, words in sorted(grouped.items(), key=lambda kv: min(w[3] for w in kv[1])):
        text = " ".join(str(w[0]) for w in words)
        size = statistics.median(float(w[5]) for w in words)
        lines.append(LayoutLine(text=text, size=size, y_ratio=min(w[3] for w in words) / height))
    return PageLayout(page_number=page_number, lines=lines)


# ------------------------------------------------------------------ validate


def stage_validate(ctx: StageContext) -> StageResult:
    resource, key, _ = _load(ctx)
    with original_path(key) as path:
        try:
            detected = detect_file(path, resource.original_filename)
        except DetectionError as exc:
            raise PermanentError(exc.message, details={"code": exc.code}) from exc
        details: dict[str, Any] = {"format": detected.format, "mime": detected.mime}
        if detected.kind == FileKind.PDF:
            from app.processing.pdf.engine import pdf_document

            with pdf_document(path) as doc:
                details["page_count"] = doc.page_count
                details["needs_password"] = bool(doc.needs_pass)
        elif detected.kind == FileKind.IMAGE:
            from app.processing.image.optimize import inspect_image

            info = inspect_image(path)
            details["dimensions"] = [info.width, info.height]
    return StageResult(message=f"Valid {detected.format.upper()} file", details=details)


# ------------------------------------------------------------------- inspect


def _reset_pages_if_needed(
    db: Session, resource_id: str, count: int, reset: bool
) -> dict[int, DocumentPage]:
    existing = {p.page_number: p for p in _pages(db, resource_id)}
    if reset or (existing and len(existing) != count):
        db.execute(delete(PageExtraction).where(PageExtraction.resource_id == resource_id))
        db.execute(delete(DocumentPage).where(DocumentPage.resource_id == resource_id))
        db.flush()
        return {}
    return existing


def stage_inspect(ctx: StageContext) -> StageResult:
    resource, key, options = _load(ctx)
    reset = bool(ctx.payload.get("reset_pages"))
    ocr_mode = options.ocr.mode
    with original_path(key) as path:
        if resource.file_kind == FileKind.PDF:
            from app.processing.pdf.inspect import inspect_pdf

            inspection = inspect_pdf(path, min_text_chars=options.ocr.min_text_chars_for_text_layer)
            summary = inspection.summary()
            with ctx.db() as db:
                res = db.get(Resource, ctx.rid)
                assert res is not None
                res.page_count = inspection.page_count
                first = inspection.pages[0]
                res.width, res.height = first.width, first.height
                res.doc_metadata = {
                    "pdf": inspection.metadata,
                    "fonts": [f.__dict__ for f in inspection.fonts[:200]],
                    "has_xml_metadata": inspection.has_xml_metadata,
                }
                res.inspection = {
                    **summary,
                    "outline": [list(e) for e in inspection.outline[:3000]],
                }
                existing = _reset_pages_if_needed(db, ctx.rid, inspection.page_count, reset)
                for info in inspection.pages:
                    page = existing.get(info.page_number)
                    if page is None:
                        page = DocumentPage(
                            id=new_id(), resource_id=ctx.rid, page_number=info.page_number
                        )
                        db.add(page)
                    page.page_label = info.label
                    page.unit = "page"
                    page.width, page.height, page.rotation = info.width, info.height, info.rotation
                    page.classification = info.classification
                    page.has_text_layer = info.text_chars > 0
                    page.text_layer_chars = info.text_chars
                    page.text_layer_quality = info.text_quality
                    page.image_coverage = info.image_coverage
                    page.image_count = info.image_count
                    needs = info.needs_ocr or ocr_mode == "force"
                    page.needs_ocr = needs
                    page.ocr_status = (
                        OcrStatus.PENDING
                        if needs and ocr_mode != "off"
                        else (OcrStatus.SKIPPED if needs else OcrStatus.NOT_NEEDED)
                    )
                res.ocr_status = (
                    OcrStatus.PENDING
                    if any(p.needs_ocr for p in inspection.pages)
                    else OcrStatus.NOT_NEEDED
                )
            counts = summary["page_classification"]
            message = f"{inspection.page_count} pages ({summary['document_type']}); " + ", ".join(
                f"{v} {k}" for k, v in sorted(counts.items())
            )
            return StageResult(message=message, details=summary)

        if resource.file_kind == FileKind.IMAGE:
            from app.processing.image.optimize import inspect_image

            image_info = inspect_image(path)
            needs = options.ocr.ocr_images and ocr_mode != "off"
            with ctx.db() as db:
                res = db.get(Resource, ctx.rid)
                assert res is not None
                res.page_count = 1
                res.width, res.height = image_info.width, image_info.height
                res.doc_metadata = {"image": image_info.as_dict()}
                res.inspection = {"document_type": "image", "page_classification": {"image": 1}}
                existing = _reset_pages_if_needed(db, ctx.rid, 1, reset)
                page = existing.get(1) or DocumentPage(
                    id=new_id(), resource_id=ctx.rid, page_number=1
                )
                if page.id not in {p.id for p in existing.values()}:
                    db.add(page)
                page.unit = "image"
                page.width, page.height = float(image_info.width), float(image_info.height)
                page.classification = PageClassification.IMAGE
                page.image_count = 1
                page.image_coverage = 1.0
                page.needs_ocr = needs
                page.ocr_status = OcrStatus.PENDING if needs else OcrStatus.SKIPPED
                res.ocr_status = OcrStatus.PENDING if needs else OcrStatus.SKIPPED
            return StageResult(
                message=f"{image_info.width}×{image_info.height} px {image_info.format or ''} image".strip(),
                details=image_info.as_dict(),
            )

        # DOCX / PPTX
        from app.processing.office.extract import extract_docx, extract_pptx

        extraction = (
            extract_docx(path) if resource.file_kind == FileKind.DOCX else extract_pptx(path)
        )
        with ctx.db() as db:
            res = db.get(Resource, ctx.rid)
            assert res is not None
            res.page_count = len(extraction.units)
            res.doc_metadata = {"office": extraction.metadata}
            res.inspection = {
                "document_type": resource.file_kind,
                "unit": extraction.unit,
                "units": len(extraction.units),
                "images_total": extraction.image_count,
                "tables_total": extraction.table_count,
                "notes": extraction.notes,
            }
            res.ocr_status = OcrStatus.NOT_NEEDED
            existing = _reset_pages_if_needed(db, ctx.rid, len(extraction.units), reset)
            for unit in extraction.units:
                page = existing.get(unit.number)
                if page is None:
                    page = DocumentPage(id=new_id(), resource_id=ctx.rid, page_number=unit.number)
                    db.add(page)
                page.unit = extraction.unit
                page.classification = PageClassification.TEXT
                page.needs_ocr = False
                page.ocr_status = OcrStatus.NOT_NEEDED
        noun = {"slide": "slides", "page": "pages", "segment": "segments"}[extraction.unit]
        return StageResult(
            message=f"{len(extraction.units)} {noun}, {extraction.table_count} tables, {extraction.image_count} images",
            details=extraction.metadata,
        )


# ------------------------------------------------------------------ previews


def stage_previews(ctx: StageContext) -> StageResult:
    resource, key, options = _load(ctx)
    width = options.processing.thumbnail_width
    with original_path(key) as path:
        if resource.file_kind == FileKind.PDF:
            from app.processing.pdf.render import render_thumbnail

            data, w, h = render_thumbnail(path, width)
        elif resource.file_kind == FileKind.IMAGE:
            from app.processing.image.optimize import make_thumbnail

            data, w, h = make_thumbnail(path, width)
        else:
            from app.processing.office.convert import convert_to_pdf, libreoffice_binary
            from app.processing.pdf.render import render_thumbnail

            binary = libreoffice_binary(get_settings().libreoffice_cmd)
            if binary is None:
                return StageResult.skipped(
                    "LibreOffice is not configured; visual previews are unavailable."
                )
            pdf = convert_to_pdf(binary, path, ctx.work_dir / "preview")
            data, w, h = render_thumbnail(pdf, width)
            with ctx.db() as db:
                preview = record_file(
                    db,
                    key=keys.preview_pdf_key(ctx.rid, f"v{resource.file_version}"),
                    role=FileRole.PREVIEW_PDF,
                    mime_type="application/pdf",
                    size=pdf.stat().st_size,
                    sha256=None,
                    resource_id=ctx.rid,
                    download_name=f"{Path(resource.original_filename).stem}-preview.pdf",
                )
                get_storage().put_file(preview.storage_key, pdf)
                res = db.get(Resource, ctx.rid)
                assert res is not None
                res.preview_pdf_file_id = preview.id
    with ctx.db() as db:
        thumb = store_bytes(
            db,
            keys.thumbnail_key(ctx.rid, f"cover-v{resource.file_version}"),
            data,
            role=FileRole.THUMBNAIL,
            mime_type="image/webp",
            resource_id=ctx.rid,
            width=w,
            height=h,
            page_number=1,
        )
        res = db.get(Resource, ctx.rid)
        assert res is not None
        res.thumbnail_file_id = thumb.id
    return StageResult(message=f"Thumbnail {w}×{h}")


# ------------------------------------------------------------------ optimize


def stage_optimize(ctx: StageContext) -> StageResult:
    resource, key, options = _load(ctx)
    profile_override = ctx.payload.get("profile")
    if resource.file_kind not in {FileKind.PDF, FileKind.IMAGE}:
        return StageResult.skipped("Optimization does not apply to Office documents.")
    profile_name = str(
        profile_override
        or (options.pdf_profile if resource.file_kind == FileKind.PDF else options.image_profile)
    )
    if profile_name == "original":
        return StageResult.skipped("Profile 'Original': the file is kept unchanged.")
    run_id = new_id()
    width: int | None = None
    height: int | None = None
    variants: list[Any] = []
    raw_result: Any
    with original_path(key) as path:
        if resource.file_kind == FileKind.PDF:
            from app.processing.pdf.optimize import PROFILES, optimize_pdf, profile_from_custom

            profile = (
                profile_from_custom(options.processing.pdf_custom)
                if profile_name == "custom"
                else PROFILES[profile_name]
            )
            ctx.progress(0.05, f"Optimizing with '{profile_name}' profile", force=True)
            raw_result = optimize_pdf(
                path, ctx.work_dir, profile, verify=options.processing.verify_optimized_output
            )
            output_path, ext, mime = raw_result.output_path, "pdf", "application/pdf"
        else:
            from app.processing.image.optimize import PROFILES as IMAGE_PROFILES
            from app.processing.image.optimize import optimize_image
            from app.processing.image.optimize import profile_from_custom as image_custom

            iprofile = (
                image_custom(options.processing.image_custom)
                if profile_name == "custom"
                else IMAGE_PROFILES[profile_name]
            )
            image_result = optimize_image(path, iprofile)
            raw_result = image_result
            output_path = None
            variants = image_result.variants
            ext, mime = "bin", "application/octet-stream"
            if image_result.output is not None:
                output_path = ctx.work_dir / f"optimized.{image_result.output.ext}"
                output_path.write_bytes(image_result.output.data)
                ext, mime = image_result.output.ext, image_result.output.mime
                width, height = image_result.output.width, image_result.output.height
    summary = _OptimizationSummary.of(raw_result)

    with ctx.db() as db:
        res = db.get(Resource, ctx.rid)
        assert res is not None
        source = db.get(StoredFile, res.original_file_id) if res.original_file_id else None
        output_file: StoredFile | None = None
        if summary.status == "succeeded" and output_path is not None:
            stem = Path(res.original_filename).stem
            obj = get_storage().put_file(keys.optimized_key(ctx.rid, run_id, ext), output_path)
            output_file = record_file(
                db,
                key=obj.key,
                role=FileRole.OPTIMIZED,
                mime_type=mime,
                size=obj.size,
                sha256=obj.sha256,
                resource_id=ctx.rid,
                width=width,
                height=height,
                profile=profile_name,
                download_name=f"{stem}-{profile_name}.{ext}",
            )
            res.optimized_file_id = output_file.id
            for variant in variants:
                vkey = keys.variant_key(ctx.rid, run_id, variant.format, variant.ext)
                vobj = get_storage().put_bytes(vkey, variant.data)
                record_file(
                    db,
                    key=vkey,
                    role=FileRole.VARIANT,
                    mime_type=variant.mime,
                    size=vobj.size,
                    sha256=vobj.sha256,
                    resource_id=ctx.rid,
                    width=variant.width,
                    height=variant.height,
                    variant=variant.format,
                    profile=profile_name,
                    download_name=f"{stem}-{profile_name}.{variant.ext}",
                )
        db.add(
            OptimizationRun(
                id=run_id,
                resource_id=ctx.rid,
                job_id=ctx.job_id,
                source_file_id=source.id if source else None,
                output_file_id=output_file.id if output_file else None,
                kind=resource.file_kind,
                profile=profile_name,
                settings=_jsonable(summary.settings),
                status=summary.status,
                original_size=summary.original_size,
                output_size=output_file.size_bytes if output_file else summary.output_size,
                duration_ms=summary.duration_ms,
                verification=_jsonable(summary.verification),
                stats=_jsonable(summary.stats),
                message=summary.message,
            )
        )
        activity.record(
            db,
            "resource.optimized"
            if summary.status == "succeeded"
            else "resource.optimization_" + summary.status,
            f"{res.title}: {summary.message}",
            resource_id=ctx.rid,
            data={"profile": profile_name, "status": summary.status},
        )
    if summary.status in {"failed", "failed_verification"}:
        return StageResult(message=summary.message, details={"status": summary.status}, warnings=1)
    return StageResult(
        message=summary.message, details={"status": summary.status, "profile": profile_name}
    )


@dataclass
class _OptimizationSummary:
    status: str
    message: str
    settings: dict[str, Any]
    original_size: int
    output_size: int | None
    duration_ms: int
    verification: dict[str, Any]
    stats: dict[str, Any]

    @classmethod
    def of(cls, result: Any) -> _OptimizationSummary:
        output_size = getattr(result, "output_size", None)
        output = getattr(result, "output", None)
        if output_size is None and output is not None:
            output_size = len(output.data)
        return cls(
            status=result.status,
            message=result.message,
            settings=result.settings,
            original_size=result.original_size,
            output_size=output_size,
            duration_ms=result.duration_ms,
            verification=result.verification,
            stats=result.stats,
        )


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


# -------------------------------------------------------------- extract text


def stage_extract_text(ctx: StageContext) -> StageResult:
    resource, key, options = _load(ctx)
    if resource.file_kind == FileKind.IMAGE:
        return StageResult.skipped("Images have no text layer; text comes from OCR.")
    layouts: dict[int, list[LayoutLine]] = {}
    with original_path(key) as path:
        if resource.file_kind == FileKind.PDF:
            from app.processing.pdf.engine import PDF_LOCK, open_pdf
            from app.processing.pdf.extract import extract_page

            with ctx.db() as db:
                plan = {p.page_number: p.classification for p in _pages(db, ctx.rid)}
            total = len(plan)
            extracted = tables = 0
            with PDF_LOCK:
                doc = open_pdf(path)
                try:
                    batch: list[tuple[int, str, list[str], bool]] = []
                    for index, (number, classification) in enumerate(sorted(plan.items())):
                        if classification in {PageClassification.BLANK, PageClassification.SCANNED}:
                            continue
                        page_result = extract_page(
                            doc.load_page(number - 1),
                            detect_tables=options.processing.detect_tables,
                        )
                        usable = classification in {
                            PageClassification.TEXT,
                            PageClassification.MIXED,
                        }
                        if usable:
                            layouts[number] = page_result.lines
                        tables += len(page_result.tables)
                        batch.append((number, page_result.text, page_result.tables, usable))
                        if len(batch) >= PAGE_BATCH:
                            extracted += _save_text_layer(ctx, batch)
                            batch = []
                        ctx.progress(
                            (index + 1) / max(1, total),
                            f"Extracting text: page {number} of {total}",
                        )
                    extracted += _save_text_layer(ctx, batch)
                finally:
                    doc.close()
            with ctx.db() as db:
                _write_layout(db, ctx.rid, "text-layer", layouts)
            return StageResult(
                message=f"Text layer extracted from {extracted} of {total} pages ({tables} tables)",
                details={"pages_with_text": extracted, "tables": tables},
            )

        from app.processing.office.extract import extract_docx, extract_pptx

        extraction = (
            extract_docx(path) if resource.file_kind == FileKind.DOCX else extract_pptx(path)
        )
    method = ExtractionMethod.DOCX if resource.file_kind == FileKind.DOCX else ExtractionMethod.PPTX
    with ctx.db() as db:
        pages = {p.page_number: p for p in _pages(db, ctx.rid)}
        for unit in extraction.units:
            page = pages.get(unit.number)
            if page is None:
                continue
            db.execute(
                update(PageExtraction)
                .where(PageExtraction.page_id == page.id)
                .values(is_selected=False)
            )
            db.add(
                PageExtraction(
                    id=new_id(), page_id=page.id, resource_id=ctx.rid, page_number=unit.number,
                    method=method, engine=method, text=unit.text, word_count=word_count(unit.text),
                    is_selected=True, notes=extraction.notes,
                )
            )  # fmt: skip
            page.raw_text = unit.text
            page.extraction_method = method
            page.has_text_layer = bool(unit.text.strip())
            layouts[unit.number] = unit.lines
        _write_layout(db, ctx.rid, "office", layouts)
    return StageResult(message=f"Extracted text from {len(extraction.units)} {extraction.unit}s")


def _save_text_layer(ctx: StageContext, batch: list[tuple[int, str, list[str], bool]]) -> int:
    if not batch:
        return 0
    saved = 0
    with ctx.db() as db:
        pages = {p.page_number: p for p in _pages(db, ctx.rid)}
        for number, text, tables, usable in batch:
            page = pages.get(number)
            if page is None:
                continue
            db.execute(
                update(PageExtraction)
                .where(
                    PageExtraction.page_id == page.id,
                    PageExtraction.method == ExtractionMethod.TEXT_LAYER,
                )
                .values(is_selected=False)
            )
            db.add(
                PageExtraction(
                    id=new_id(), page_id=page.id, resource_id=ctx.rid, page_number=number,
                    method=ExtractionMethod.TEXT_LAYER, engine="pymupdf", text=text,
                    word_count=word_count(text), is_selected=usable,
                    notes=[] if usable else ["text layer judged unusable (garbled encoding)"],
                    settings={"tables": len(tables)},
                )
            )  # fmt: skip
            if usable:
                page.raw_text = text
                page.extraction_method = ExtractionMethod.TEXT_LAYER
                saved += 1
            page.blocks = [{"type": "table", "markdown": t} for t in tables]
    return saved


# ----------------------------------------------------------------------- OCR


def stage_ocr(ctx: StageContext) -> StageResult:
    resource, key, options = _load(ctx)
    settings = get_settings()
    page_filter = set(ctx.payload.get("pages") or [])
    overrides = ctx.payload.get("ocr") or {}
    ocr_settings = options.ocr.model_copy(
        update={k: v for k, v in overrides.items() if k in OcrSettings.model_fields}
    )

    with ctx.db() as db:
        targets = [
            p.page_number
            for p in _pages(db, ctx.rid)
            if p.ocr_status == OcrStatus.PENDING
            and (not page_filter or p.page_number in page_filter)
        ]
    if not targets:
        return StageResult.skipped("No pages need OCR.")
    if ocr_settings.mode == "off" and not page_filter:
        _mark_ocr(ctx, targets, OcrStatus.SKIPPED)
        return StageResult.skipped("OCR is turned off in processing settings.")

    from app.processing.ocr.service import get_engine, run_ocr

    engine = get_engine(settings.tesseract_cmd, settings.ocr_timeout_seconds)
    if not engine.available():
        _mark_ocr(ctx, targets, OcrStatus.SKIPPED)
        with ctx.db() as db:
            res = db.get(Resource, ctx.rid)
            if res is not None:
                res.ocr_status = OcrStatus.SKIPPED
        return StageResult.skipped(
            f"OCR engine '{settings.tesseract_cmd}' is not installed; {len(targets)} page(s) need OCR.",
            pages=targets,
        )
    installed = engine.languages()
    requested = [lang for lang in ocr_settings.languages.split("+") if lang]
    languages = [lang for lang in requested if lang in installed]
    notes = []
    if len(languages) < len(requested):
        missing = sorted(set(requested) - set(languages))
        notes.append(f"Language pack(s) not installed and skipped: {', '.join(missing)}")
    if not languages:
        raise PermanentError(f"None of the OCR languages ({ocr_settings.languages}) are installed.")
    lang_arg = "+".join(languages)

    done = low = failed = 0
    confidences: list[float] = []
    with original_path(key) as path:
        doc = None
        if resource.file_kind == FileKind.PDF:
            from app.processing.pdf.engine import PDF_LOCK, open_pdf

            PDF_LOCK.acquire()
            doc = open_pdf(path)
        try:
            for index, number in enumerate(targets):
                ctx.progress(
                    index / len(targets),
                    f"OCR page {number} ({index + 1} of {len(targets)})",
                    force=index == 0,
                )
                try:
                    if doc is not None:
                        from app.processing.pdf.render import page_to_image

                        image = page_to_image(doc.load_page(number - 1), dpi=ocr_settings.dpi)
                        dpi = ocr_settings.dpi
                    else:
                        from app.processing.image.optimize import load_upright

                        image = load_upright(path)
                        dpi = int((image.info.get("dpi") or (300, 300))[0]) or 300
                    outcome = run_ocr(engine, image, ocr_settings, languages=lang_arg, dpi=dpi)
                except Exception as exc:  # one page failing must not stop the document
                    failed += 1
                    _record_ocr_failure(ctx, number, str(getattr(exc, "message", exc)))
                    continue
                select_ocr = (
                    resource.file_kind == FileKind.IMAGE
                    or ocr_settings.mode == "force"
                    or bool(page_filter)
                )
                _save_ocr(ctx, number, outcome, ocr_settings, select_ocr=select_ocr)
                done += 1
                if outcome.confidence is not None:
                    confidences.append(outcome.confidence)
                if outcome.low_confidence:
                    low += 1
        finally:
            if doc is not None:
                doc.close()
                PDF_LOCK.release()
    with ctx.db() as db:
        res = db.get(Resource, ctx.rid)
        if res is not None:
            pages = _pages(db, ctx.rid)
            statuses = {p.ocr_status for p in pages if p.needs_ocr}
            if not statuses:
                res.ocr_status = OcrStatus.NOT_NEEDED
            elif OcrStatus.FAILED in statuses and statuses <= {OcrStatus.FAILED}:
                res.ocr_status = OcrStatus.FAILED
            elif OcrStatus.FAILED in statuses or OcrStatus.PENDING in statuses:
                res.ocr_status = OcrStatus.PARTIAL
            elif OcrStatus.LOW_CONFIDENCE in statuses:
                res.ocr_status = OcrStatus.LOW_CONFIDENCE
            else:
                res.ocr_status = OcrStatus.COMPLETED
    mean = round(sum(confidences) / len(confidences), 1) if confidences else None
    message = f"OCR completed on {done} page(s)" + (
        f", mean confidence {mean}" if mean is not None else ""
    )
    if low:
        message += f"; {low} low-confidence page(s)"
    if failed:
        message += f"; {failed} failed"
    if failed and not done:
        raise PermanentError(f"OCR failed on all {failed} page(s).")
    return StageResult(
        message=message,
        details={
            "pages": done,
            "low_confidence": low,
            "failed": failed,
            "mean_confidence": mean,
            "notes": notes,
            "languages": lang_arg,
        },
        warnings=1 if failed else 0,
    )


def _mark_ocr(ctx: StageContext, numbers: list[int], status: str) -> None:
    with ctx.db() as db:
        db.execute(
            update(DocumentPage)
            .where(DocumentPage.resource_id == ctx.rid, DocumentPage.page_number.in_(numbers))
            .values(ocr_status=status)
        )


def _record_ocr_failure(ctx: StageContext, number: int, message: str) -> None:
    with ctx.db() as db:
        page = db.scalars(
            select(DocumentPage).where(
                DocumentPage.resource_id == ctx.rid, DocumentPage.page_number == number
            )
        ).first()
        if page is not None:
            page.ocr_status = OcrStatus.FAILED
            flags = set(page.flags or [])
            flags.add("ocr_failed")
            page.flags = sorted(flags)
            db.add(
                PageExtraction(
                    id=new_id(), page_id=page.id, resource_id=ctx.rid, page_number=number,
                    method=ExtractionMethod.OCR, engine="tesseract", text="", notes=[message[:500]],
                )
            )  # fmt: skip


def _save_ocr(
    ctx: StageContext, number: int, outcome: Any, ocr_settings: OcrSettings, *, select_ocr: bool
) -> None:
    extraction_id = new_id()
    payload = json.dumps(outcome.result.words_payload(), separators=(",", ":")).encode("utf-8")
    with ctx.db() as db:
        page = db.scalars(
            select(DocumentPage).where(
                DocumentPage.resource_id == ctx.rid, DocumentPage.page_number == number
            )
        ).first()
        if page is None:
            return
        data_file = store_bytes(
            db,
            keys.ocr_data_key(ctx.rid, number, extraction_id),
            payload,
            role=FileRole.OCR_DATA,
            mime_type="application/json",
            resource_id=ctx.rid,
            page_number=number,
            make_current=False,
        )
        use_ocr = (
            select_ocr
            or page.extraction_method != ExtractionMethod.TEXT_LAYER
            or not (page.raw_text or "").strip()
        )
        if use_ocr:
            db.execute(
                update(PageExtraction)
                .where(PageExtraction.page_id == page.id)
                .values(is_selected=False)
            )
        db.add(
            PageExtraction(
                id=extraction_id,
                page_id=page.id,
                resource_id=ctx.rid,
                page_number=number,
                method=ExtractionMethod.OCR,
                engine=outcome.result.engine,
                engine_version=outcome.result.engine_version,
                settings=outcome.settings_record(ocr_settings),
                text=outcome.result.text,
                confidence=outcome.confidence,
                word_count=outcome.result.word_count,
                low_confidence_words=outcome.result.low_confidence_words,
                duration_ms=sum(a.duration_ms for a in outcome.attempts),
                is_selected=use_ocr,
                data_file_id=data_file.id,
            )
        )
        if use_ocr:
            page.raw_text = outcome.result.text
            page.extraction_method = ExtractionMethod.OCR
        page.ocr_confidence = outcome.confidence
        page.ocr_engine = f"{outcome.result.engine} {outcome.result.engine_version or ''}".strip()
        page.ocr_status = (
            OcrStatus.LOW_CONFIDENCE if outcome.low_confidence else OcrStatus.COMPLETED
        )
        flags = set(page.flags or [])
        flags.discard("ocr_failed")
        if outcome.low_confidence:
            flags.add("low_ocr_confidence")
        else:
            flags.discard("low_ocr_confidence")
        if outcome.rotation_applied:
            flags.add("rotated")
        page.flags = sorted(flags)


# ----------------------------------------------------------------- normalize


def stage_normalize(ctx: StageContext) -> StageResult:
    with ctx.db() as db:
        pages = _pages(db, ctx.rid)
        raw = [p.raw_text or "" for p in pages]
        ids = [p.id for p in pages]
    cleaned = clean_document(raw)
    totals: dict[str, int] = {}
    attribution: list[str] = []
    languages: list[str] = []
    with ctx.db() as db:
        for page_id, (text, report) in zip(ids, cleaned, strict=True):
            page = db.get(DocumentPage, page_id)
            if page is None:
                continue
            page.cleaned_text = text
            page.cleaning_report = report.as_dict()
            page.word_count = word_count(page.best_text)
            guess = detect_language(page.best_text)
            page.language = guess.code if guess.code != "und" else None
            if page.language:
                languages.append(page.language)
            for key, value in report.as_dict().items():
                if isinstance(value, int):
                    totals[key] = totals.get(key, 0) + value
            for line in report.attribution:
                if line not in attribution:
                    attribution.append(line)
        res = db.get(Resource, ctx.rid)
        assert res is not None
        pages = _pages(db, ctx.rid)
        sample = "\n".join(p.best_text for p in pages[:40])
        guess = detect_language(sample)
        res.language = guess.code if guess.code != "und" else None
        res.language_confidence = guess.confidence
        res.word_count = sum(p.word_count for p in pages)
        with_text = sum(1 for p in pages if p.best_text.strip())
        content_pages = sum(1 for p in pages if p.classification != PageClassification.BLANK)
        if with_text == 0:
            res.text_status = TextStatus.NO_TEXT
        elif with_text < content_pages:
            res.text_status = TextStatus.PARTIAL
        else:
            res.text_status = TextStatus.EXTRACTED
        inspection = dict(res.inspection or {})
        inspection["attribution"] = attribution[:20]
        inspection["cleaning"] = totals
        res.inspection = inspection
    return StageResult(
        message=f"Cleaned {len(ids)} page(s); {with_text} with text; language {res.language or 'unknown'}",
        details={"totals": totals, "attribution": attribution[:20]},
    )


# ----------------------------------------------------------------- structure


def stage_structure(ctx: StageContext) -> StageResult:
    with ctx.db() as db:
        manual = db.scalars(
            select(DocumentSection.id).where(
                DocumentSection.resource_id == ctx.rid,
                DocumentSection.is_active.is_(True),
                DocumentSection.source == SectionSource.MANUAL,
            )
        ).first()
        if manual and not ctx.payload.get("replace_manual"):
            return StageResult.skipped("Manually edited structure is preserved.")
        res = db.get(Resource, ctx.rid)
        assert res is not None
        title, kind, page_count = res.title, res.file_kind, res.page_count or 0
        outline_raw = (res.inspection or {}).get("outline") or []
        pages = _pages(db, ctx.rid)
        page_meta = [(p.page_number, p.extraction_method, p.raw_text or "", p.id) for p in pages]
        ocr_files = {
            e.page_number: e.data_file_id
            for e in db.scalars(
                select(PageExtraction).where(
                    PageExtraction.resource_id == ctx.rid,
                    PageExtraction.is_selected.is_(True),
                    PageExtraction.method == ExtractionMethod.OCR,
                )
            )
            if e.data_file_id
        }
        ocr_keys: dict[int, str] = {}
        for number, file_id in ocr_files.items():
            stored = db.get(StoredFile, file_id)
            if stored is not None:
                ocr_keys[number] = stored.storage_key

    layout_name = "office" if kind in {FileKind.DOCX, FileKind.PPTX} else "text-layer"
    stored_layout = _read_layout(ctx.rid, layout_name)
    layouts: list[PageLayout] = []
    storage = get_storage()
    for number, method, raw, _pid in page_meta:
        if number in stored_layout and method != ExtractionMethod.OCR:
            layouts.append(PageLayout(number, stored_layout[number]))
        elif number in ocr_keys:
            try:
                layouts.append(
                    _ocr_layout(number, json.loads(storage.read_bytes(ocr_keys[number])))
                )
            except Exception:
                layouts.append(layout_from_plain_text(number, raw))
        elif raw.strip():
            layouts.append(layout_from_plain_text(number, raw))
    outline = [OutlineEntry(int(e[0]), str(e[1]), int(e[2])) for e in outline_raw if len(e) >= 3]
    sections = detect_sections(
        layouts, outline=outline, page_count=page_count, fallback_title=title
    )

    with ctx.db() as db:
        deactivate = update(DocumentSection).where(
            DocumentSection.resource_id == ctx.rid, DocumentSection.is_active.is_(True)
        )
        if not ctx.payload.get("replace_manual"):
            deactivate = deactivate.where(DocumentSection.source != SectionSource.MANUAL)
        db.execute(deactivate.values(is_active=False))
        ids: list[str] = []
        for position, section in enumerate(sections):
            sid = new_id()
            ids.append(sid)
            db.add(
                DocumentSection(
                    id=sid,
                    resource_id=ctx.rid,
                    parent_id=ids[section.parent_index]
                    if section.parent_index is not None
                    else None,
                    kind=section.kind,
                    title=section.title,
                    number=section.number,
                    level=section.level,
                    position=position,
                    start_page=section.start_page,
                    end_page=section.end_page,
                    source=section.source,
                    confidence=section.confidence,
                    is_active=True,
                    detection=_jsonable(section.detection),
                )
            )
            db.flush()
    chapters = sum(1 for s in sections if s.kind == "chapter")
    fallback = len(sections) == 1 and sections[0].detection.get("fallback")
    message = (
        "No headings found; created one section for the whole document"
        if fallback
        else f"Detected {chapters} chapter(s) and {len(sections) - chapters} section(s)/topic(s) from {sections[0].source if sections else 'n/a'}"
    )
    return StageResult(message=message, details={"sections": len(sections), "chapters": chapters})


# ------------------------------------------------------------------ classify


def stage_classify(ctx: StageContext) -> StageResult:
    with ctx.db() as db:
        res = db.get(Resource, ctx.rid)
        assert res is not None
        pages = _pages(db, ctx.rid)
        text = "\n".join(p.best_text for p in pages[:200])
        suggestions = suggest_all(text, res.original_filename, res.file_kind)
        matched = match_suggestions(db, suggestions)
        current = dict(res.suggestions or {})
        current["heuristic"] = matched
        current["heuristic_generated_at"] = utcnow().isoformat()
        res.suggestions = current
    summary = (
        ", ".join(f"{k}: {v['value']}" for k, v in matched.items() if isinstance(v, dict))
        or "no confident suggestion"
    )
    return StageResult(message=f"Suggested {summary}", details=matched)


# --------------------------------------------------------------------- index


def stage_index(ctx: StageContext) -> StageResult:
    with ctx.db() as db:
        res = db.get(Resource, ctx.rid)
        assert res is not None
        pages = _pages(db, ctx.rid)
        count = search.index_pages(db, ctx.rid, pages)
        search.index_resource(db, res)
    return StageResult(message=f"Indexed {count} page(s) for search")


# ----------------------------------------------------------- job lifecycle


def pipeline_on_start(job: Any) -> None:
    from sqlalchemy.orm import object_session

    db = object_session(job)
    if db is None or not job.resource_id:
        return
    res = db.get(Resource, job.resource_id)
    if res is not None:
        res.processing_status = ProcessingStatus.PROCESSING
        res.last_error = None


def pipeline_on_finish(job: Any, status: str) -> None:
    from sqlalchemy.orm import object_session

    db = object_session(job)
    if db is None or not job.resource_id:
        return
    res = db.get(Resource, job.resource_id)
    if res is None:
        return
    failed_stages = [s for s in job.stages if s.status == "failed"]
    if status == "completed":
        res.processing_status = (
            ProcessingStatus.PARTIAL
            if failed_stages or job.warnings_count
            else ProcessingStatus.PROCESSED
        )
        res.processed_at = utcnow()
        activity.record(
            db,
            "resource.processed",
            f"{res.title} processed" + (" with warnings" if failed_stages else ""),
            resource_id=res.id,
            entity_type="job",
            entity_id=job.id,
        )
    elif status == "failed":
        res.processing_status = ProcessingStatus.FAILED
        res.last_error = job.error_message
        if res.text_status == TextStatus.PENDING:
            res.text_status = TextStatus.FAILED
        activity.record(
            db,
            "job.failed",
            f"Processing failed for {res.title}: {job.error_message}",
            resource_id=res.id,
            entity_type="job",
            entity_id=job.id,
        )
    elif status == "cancelled":
        res.processing_status = ProcessingStatus.CANCELLED
        activity.record(
            db, "job.cancelled", f"Processing cancelled for {res.title}", resource_id=res.id
        )


RESOURCE_STAGES = {
    "validate": stage_validate,
    "inspect": stage_inspect,
    "previews": stage_previews,
    "optimize": stage_optimize,
    "extract_text": stage_extract_text,
    "ocr": stage_ocr,
    "normalize": stage_normalize,
    "structure": stage_structure,
    "classify": stage_classify,
    "index": stage_index,
}
