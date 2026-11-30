"""AI content generation grounded in document sections.

For each target (a detected section or a page range) the section's best text is split
into structure-aligned chunks with [Page N] markers. Every generated item is checked:
evidence quotes are located in the source to verify grounding and derive the true pages;
MCQs additionally go through deterministic quality rules (and optionally an AI
cross-check). Items are stored as `needs_review` (flagged when checks fail). Nothing is
approved or published automatically.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import prompts, render
from app.ai import schemas as s
from app.ai.client import AIClient, GenerationResult, UsageRecord
from app.ai.quality.grounding import GroundingResult, locate_quote, reconcile_pages, term_in_source
from app.ai.quality.mcq_checks import MCQDraft, check_mcq, jaccard
from app.core.errors import PermanentError
from app.core.ids import new_id
from app.db.enums import (
    APPROVED_STATUSES,
    ContentType,
    GenerationTask,
    KnowledgeKind,
    ReviewStatus,
)
from app.db.models import (
    MCQ,
    AIUsage,
    ContentRevision,
    DocumentPage,
    Flashcard,
    GeneratedContent,
    KnowledgeItem,
    Resource,
)
from app.db.session import session_scope
from app.processing.text.chunking import SourceChunk, build_chunks
from app.schemas.settings import AISettings

logger = logging.getLogger(__name__)

TASK_LABELS: dict[str, str] = {
    GenerationTask.CHAPTER_SUMMARY: "Chapter summary",
    GenerationTask.STUDY_NOTES: "Study notes",
    GenerationTask.TOPIC_EXPLANATION: "Topic explanation",
    GenerationTask.LEARNING_OBJECTIVES: "Learning objectives",
    GenerationTask.DEFINITIONS: "Definitions",
    GenerationTask.FORMULAS: "Formula sheet",
    GenerationTask.CONCEPTS: "Concepts & principles",
    GenerationTask.REVISION_NOTES: "Revision notes",
    GenerationTask.FLASHCARDS: "Flashcards",
    GenerationTask.MCQS: "MCQs",
}


# ------------------------------------------------------------------ context


@dataclass
class Target:
    section_id: str | None
    title: str
    start_page: int
    end_page: int

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> Target:
        return cls(
            section_id=data.get("section_id"),
            title=str(data.get("title") or f"Pages {data['start_page']}-{data['end_page']}"),
            start_page=int(data["start_page"]),
            end_page=int(data["end_page"]),
        )


@dataclass
class GenContext:
    client: AIClient
    resource_id: str
    resource_title: str
    subject: str | None
    class_name: str | None
    target: Target
    chunks: list[SourceChunk]
    job_id: str | None
    settings: AISettings
    language: str = "en"
    progress: Callable[[str], None] = field(default=lambda _m: None)

    @property
    def model_for(self) -> Callable[[str], dict[str, Any]]:
        def options(task: str) -> dict[str, Any]:
            task_settings = self.settings.tasks.get(task)
            opts: dict[str, Any] = {}
            model = task_settings.model if task_settings and task_settings.model else None
            temperature = (
                task_settings.temperature
                if task_settings and task_settings.temperature is not None
                else self.settings.default_temperature
            )
            max_tokens = (
                task_settings.max_output_tokens
                if task_settings and task_settings.max_output_tokens
                else self.settings.default_max_output_tokens
            )
            if model:
                opts["model"] = model
            if temperature is not None:
                opts["temperature"] = temperature
            if max_tokens:
                opts["max_output_tokens"] = max_tokens
            return opts

        return options

    def header(self) -> str:
        parts = [f"Document: {self.resource_title}"]
        if self.subject:
            parts.append(f"Subject: {self.subject}")
        if self.class_name:
            parts.append(f"Class: {self.class_name}")
        if self.language == "ur":
            parts.append("Write the output in Urdu.")
        return "\n".join(parts)


def usage_sink(resource_id: str | None, job_id: str | None) -> Callable[[UsageRecord], None]:
    def sink(record: UsageRecord) -> None:
        with session_scope() as db:
            db.add(
                AIUsage(
                    id=new_id(),
                    task=record.task,
                    provider=record.provider,
                    model=record.model,
                    input_tokens=record.input_tokens,
                    output_tokens=record.output_tokens,
                    cost_usd=record.cost_usd,
                    latency_ms=record.latency_ms,
                    attempts=record.attempts,
                    success=record.success,
                    error_type=record.error_type,
                    error_message=record.error_message,
                    resource_id=resource_id,
                    job_id=job_id,
                )
            )

    return sink


def load_page_texts(db: Session, resource_id: str, start: int, end: int) -> dict[int, str]:
    pages = db.scalars(
        select(DocumentPage).where(
            DocumentPage.resource_id == resource_id,
            DocumentPage.page_number >= start,
            DocumentPage.page_number <= end,
        )
    )
    return {p.page_number: p.best_text for p in pages}


def build_context(
    db: Session,
    client: AIClient,
    resource_id: str,
    target: Target,
    settings: AISettings,
    *,
    job_id: str | None,
    language: str | None = None,
) -> GenContext:
    resource = db.get(Resource, resource_id)
    if resource is None:
        raise PermanentError("The resource no longer exists.")
    texts = load_page_texts(db, resource_id, target.start_page, target.end_page)
    chunks = build_chunks(
        texts, target.start_page, target.end_page, max_tokens=settings.max_chunk_tokens
    )
    if not chunks:
        raise PermanentError(
            f"'{target.title}' (pages {target.start_page}-{target.end_page}) has no extracted text to generate from."
        )
    return GenContext(
        client=client,
        resource_id=resource_id,
        resource_title=resource.title,
        subject=resource.subject.name if resource.subject else None,
        class_name=resource.class_level.name if resource.class_level else None,
        target=target,
        chunks=chunks,
        job_id=job_id,
        settings=settings,
        language=language or settings.content_language,
    )


def _call(
    ctx: GenContext,
    task: str,
    prompt: prompts.Prompt,
    chunk: SourceChunk,
    output: type[BaseModel],
    extra: str = "",
    **fmt: Any,
) -> GenerationResult:
    instructions = prompt.instructions.format(**fmt) if fmt else prompt.instructions
    user = f"{ctx.header()}\n\n{instructions}\n{extra}\n\n" + prompts.source_block(
        chunk.text, title=ctx.target.title, pages=chunk.pages
    )
    return ctx.client.generate(
        task=task, system=prompts.SYSTEM, prompt=user, output=output, **ctx.model_for(task)
    )


# ------------------------------------------------------------ grounding


def _ground(
    evidence: str | None, claimed: list[int], chunk: SourceChunk
) -> tuple[GroundingResult, list[int]]:
    result = locate_quote(evidence, chunk)
    return result, reconcile_pages(claimed, result, chunk)


def _summarize_grounding(results: list[GroundingResult]) -> dict[str, Any]:
    counts = {"grounded": 0, "partial": 0, "ungrounded": 0, "missing": 0}
    for r in results:
        counts[r.status] += 1
    total = len(results)
    score = sum(r.score for r in results) / total if total else 0.0
    status = (
        "grounded"
        if total and counts["grounded"] / total >= 0.8
        else "partial"
        if total and (counts["grounded"] + counts["partial"]) / total >= 0.5
        else "weak"
    )
    return {
        "items": total,
        **counts,
        "score": round(score, 3),
        "status": status if total else "unchecked",
    }


def _text_hash(chunks: list[SourceChunk]) -> str:
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk.text.encode("utf-8"))
    return digest.hexdigest()


def snapshot(entity: Any) -> dict[str, Any]:
    fields = [c.key for c in entity.__table__.columns]
    data = {}
    for name in fields:
        value = getattr(entity, name)
        data[name] = value.isoformat() if hasattr(value, "isoformat") else value
    return json.loads(json.dumps(data, default=str))


def add_revision(
    db: Session, entity_type: str, entity: Any, action: str, note: str | None = None
) -> None:
    count = db.scalar(
        select(ContentRevision.revision)
        .where(ContentRevision.entity_type == entity_type, ContentRevision.entity_id == entity.id)
        .order_by(ContentRevision.revision.desc())
        .limit(1)
    )
    db.add(
        ContentRevision(
            id=new_id(),
            entity_type=entity_type,
            entity_id=entity.id,
            revision=(count or 0) + 1,
            action=action,
            status=entity.status,
            snapshot=snapshot(entity),
            note=note,
        )
    )


@dataclass
class Replacement:
    entity_type: str
    entity_id: str


def _supersede(
    db: Session, model: type[Any], entity_type: str, replacement: Replacement | None, new_item: Any
) -> None:
    """Link a regenerated item to the item it replaces. Approved items stay approved until
    the admin explicitly approves the replacement."""
    if replacement is None or replacement.entity_type != entity_type:
        return
    old = db.get(model, replacement.entity_id)
    if old is None:
        return
    new_item.parent_id = old.id
    new_item.version = old.version + 1
    if old.status not in APPROVED_STATUSES:
        old.status = ReviewStatus.SUPERSEDED
        old.superseded_by_id = new_item.id
        add_revision(
            db, entity_type, old, "superseded", note=f"Replaced by regenerated item {new_item.id}"
        )


# --------------------------------------------------------- content items


def _save_content(
    ctx: GenContext,
    content_type: str,
    title: str,
    body: BaseModel,
    markdown: str,
    grounding: dict[str, Any],
    pages: list[int],
    result: GenerationResult,
    prompt_version: str,
    replacement: Replacement | None,
) -> str:
    with session_scope() as db:
        item = GeneratedContent(
            id=new_id(),
            resource_id=ctx.resource_id,
            section_id=ctx.target.section_id,
            generation_job_id=ctx.job_id,
            content_type=content_type,
            title=title[:500],
            body=body.model_dump(mode="json"),
            body_markdown=markdown,
            language=ctx.language,
            source_pages=sorted(set(pages)),
            grounding=grounding,
            source_text_hash=_text_hash(ctx.chunks),
            provider=result.provider,
            model=result.model,
            prompt_version=prompt_version,
            status=ReviewStatus.NEEDS_REVIEW,
            flagged=grounding.get("status") == "weak",
            flag_reason="Most statements could not be matched to the source text."
            if grounding.get("status") == "weak"
            else None,
            quality={"grounding": grounding},
        )
        db.add(item)
        db.flush()
        _supersede(db, GeneratedContent, "content", replacement, item)
        add_revision(db, "content", item, "generated" if replacement is None else "regenerated")
        return item.id


def gen_summary(ctx: GenContext, replacement: Replacement | None = None) -> int:
    partials: list[tuple[s.SummaryOutput, SourceChunk, GenerationResult]] = []
    for chunk in ctx.chunks:
        ctx.progress(f"Summarizing part {chunk.index + 1} of {chunk.total}")
        result = _call(ctx, "summary", prompts.SUMMARY, chunk, s.SummaryOutput)
        partials.append((result.data, chunk, result))
    if len(partials) == 1:
        summary, chunk, result = partials[0]
        version = prompts.SUMMARY.version
    else:
        combined_text = "\n\n".join(
            f"[Page {c.pages[0]}]\nPart {i + 1} summary (pages {c.pages[0]}-{c.pages[-1]}):\n{p.detailed_summary}"
            for i, (p, c, _r) in enumerate(partials)
        )
        combined_chunk = SourceChunk(
            text=combined_text, pages=sorted({p for c in ctx.chunks for p in c.pages})
        )
        result = _call(ctx, "summary", prompts.SUMMARY_COMBINE, combined_chunk, s.SummaryOutput)
        summary = result.data
        version = prompts.SUMMARY_COMBINE.version
        chunk = SourceChunk(
            text="\n\n".join(c.text for c in ctx.chunks),
            pages=combined_chunk.pages,
            page_offsets=_merge_offsets(ctx.chunks),
        )
    checks: list[GroundingResult] = []
    pages: list[int] = []
    for item in [*summary.key_concepts, *summary.important_points]:
        g, item_pages = _ground(item.evidence, item.pages, chunk)
        item.pages = item_pages
        checks.append(g)
        pages += item_pages
    _save_content(
        ctx, ContentType.CHAPTER_SUMMARY, f"Summary: {ctx.target.title}", summary, render.summary_md(summary),
        _summarize_grounding(checks), pages or chunk.pages, result, version, replacement,
    )  # fmt: skip
    return 1


def _merge_offsets(chunks: list[SourceChunk]) -> list[tuple[int, int]]:
    offsets: list[tuple[int, int]] = []
    cursor = 0
    for chunk in chunks:
        offsets += [(cursor + o, p) for o, p in chunk.page_offsets]
        cursor += len(chunk.text) + 2
    return offsets


def gen_notes(ctx: GenContext, replacement: Replacement | None = None) -> int:
    sections: list[s.NotesSection] = []
    checks: list[GroundingResult] = []
    title = ctx.target.title
    result: GenerationResult | None = None
    for chunk in ctx.chunks:
        ctx.progress(f"Writing notes for part {chunk.index + 1} of {chunk.total}")
        result = _call(ctx, "notes", prompts.NOTES, chunk, s.NotesOutput)
        notes: s.NotesOutput = result.data
        if chunk.index == 0:
            title = notes.title
        for section in notes.sections:
            g, section.pages = _ground(section.evidence, section.pages, chunk)
            checks.append(g)
            sections.append(section)
    assert result is not None
    merged = s.NotesOutput(title=title, sections=sections)
    pages = sorted({p for sec in sections for p in sec.pages})
    _save_content(
        ctx, ContentType.STUDY_NOTES, f"Notes: {ctx.target.title}", merged, render.notes_md(merged),
        _summarize_grounding(checks), pages, result, prompts.NOTES.version, replacement,
    )  # fmt: skip
    return 1


def _single(
    ctx: GenContext, task: str, prompt: prompts.Prompt, output: type[BaseModel]
) -> tuple[Any, SourceChunk, GenerationResult]:
    # Topic-level outputs use the first chunk; long sections are trimmed by chunking.
    chunk = ctx.chunks[0]
    result = _call(ctx, task, prompt, chunk, output)
    return result.data, chunk, result


def gen_topic_explanation(ctx: GenContext, replacement: Replacement | None = None) -> int:
    out, chunk, result = _single(
        ctx, "topic_explanation", prompts.TOPIC_EXPLANATION, s.TopicExplanationOutput
    )
    g, out.pages = _ground(out.evidence, out.pages, chunk)
    _save_content(
        ctx, ContentType.TOPIC_EXPLANATION, f"Explanation: {out.topic}", out, render.topic_md(out),
        _summarize_grounding([g]), out.pages, result, prompts.TOPIC_EXPLANATION.version, replacement,
    )  # fmt: skip
    return 1


def gen_objectives(ctx: GenContext, replacement: Replacement | None = None) -> int:
    out, chunk, result = _single(ctx, "learning_objectives", prompts.OBJECTIVES, s.ObjectivesOutput)
    _save_content(
        ctx, ContentType.LEARNING_OBJECTIVES, f"Learning objectives: {ctx.target.title}", out,
        render.objectives_md(out), {"status": "unchecked", "note": "Objectives describe outcomes, not facts."},
        chunk.pages, result, prompts.OBJECTIVES.version, replacement,
    )  # fmt: skip
    return 1


def gen_revision(ctx: GenContext, replacement: Replacement | None = None) -> int:
    out, chunk, result = _single(ctx, "revision", prompts.REVISION, s.RevisionOutput)
    checks = []
    for fact in out.key_facts:
        g, fact.pages = _ground(fact.evidence, fact.pages, chunk)
        checks.append(g)
    _save_content(
        ctx, ContentType.REVISION_NOTES, f"Revision: {ctx.target.title}", out, render.revision_md(out),
        _summarize_grounding(checks), chunk.pages, result, prompts.REVISION.version, replacement,
    )  # fmt: skip
    return 1


# ------------------------------------------------------ knowledge items


def _existing_terms(db: Session, resource_id: str, kind: str, section_id: str | None) -> set[str]:
    query = select(KnowledgeItem.term).where(
        KnowledgeItem.resource_id == resource_id,
        KnowledgeItem.kind == kind,
        KnowledgeItem.status != ReviewStatus.REJECTED,
        KnowledgeItem.status != ReviewStatus.SUPERSEDED,
    )
    if section_id:
        query = query.where(KnowledgeItem.section_id == section_id)
    return {t.casefold().strip() for t in db.scalars(query)}


def _save_knowledge(
    ctx: GenContext,
    kind: str,
    term: str,
    content: str,
    data: dict[str, Any],
    evidence: str | None,
    claimed: list[int],
    chunk: SourceChunk,
    result: GenerationResult,
    prompt_version: str,
    replacement: Replacement | None,
    *,
    require_term: bool = False,
) -> bool:
    g, pages = _ground(evidence, claimed, chunk)
    issues = []
    if g.status in {"ungrounded", "missing"}:
        issues.append("Evidence not found in the source text.")
    if require_term and not term_in_source(term, chunk):
        issues.append("The term does not appear in the source text.")
    with session_scope() as db:
        if replacement is None and term.casefold().strip() in _existing_terms(
            db, ctx.resource_id, kind, ctx.target.section_id
        ):
            return False
        item = KnowledgeItem(
            id=new_id(),
            resource_id=ctx.resource_id,
            section_id=ctx.target.section_id,
            generation_job_id=ctx.job_id,
            kind=kind,
            term=term[:500],
            content=content,
            data=data,
            subject_name=ctx.subject,
            topic_name=ctx.target.title,
            language=ctx.language,
            source_pages=pages,
            source_quote=evidence,
            grounding=g.as_dict(),
            source_text_hash=chunk.text_hash,
            provider=result.provider,
            model=result.model,
            prompt_version=prompt_version,
            status=ReviewStatus.NEEDS_REVIEW,
            flagged=bool(issues),
            flag_reason="; ".join(issues) or None,
            quality={"issues": issues, "grounding": g.status},
        )
        db.add(item)
        db.flush()
        _supersede(db, KnowledgeItem, "knowledge", replacement, item)
        add_revision(db, "knowledge", item, "generated" if replacement is None else "regenerated")
    return True


def gen_definitions(ctx: GenContext, replacement: Replacement | None = None) -> int:
    saved = 0
    for chunk in ctx.chunks:
        ctx.progress(f"Extracting definitions, part {chunk.index + 1} of {chunk.total}")
        result = _call(ctx, "definitions", prompts.DEFINITIONS, chunk, s.DefinitionsOutput)
        for d in result.data.definitions:
            saved += _save_knowledge(
                ctx, KnowledgeKind.DEFINITION, d.term, d.definition, {}, d.evidence, d.pages, chunk, result,
                prompts.DEFINITIONS.version, replacement, require_term=True,
            )  # fmt: skip
    return saved


def gen_formulas(ctx: GenContext, replacement: Replacement | None = None) -> int:
    saved = 0
    for chunk in ctx.chunks:
        ctx.progress(f"Extracting formulas, part {chunk.index + 1} of {chunk.total}")
        result = _call(ctx, "formulas", prompts.FORMULAS, chunk, s.FormulasOutput)
        for f in result.data.formulas:
            data = f.model_dump(mode="json", exclude={"evidence", "pages", "name"})
            saved += _save_knowledge(
                ctx, KnowledgeKind.FORMULA, f.name, f.expression_plain, data, f.evidence, f.pages, chunk, result,
                prompts.FORMULAS.version, replacement,
            )  # fmt: skip
    return saved


def gen_concepts(ctx: GenContext, replacement: Replacement | None = None) -> int:
    saved = 0
    for chunk in ctx.chunks:
        ctx.progress(f"Extracting concepts, part {chunk.index + 1} of {chunk.total}")
        result = _call(ctx, "concepts", prompts.CONCEPTS, chunk, s.ConceptsOutput)
        for item in result.data.items:
            saved += _save_knowledge(
                ctx, item.kind, item.name, item.content, {}, item.evidence, item.pages, chunk, result,
                prompts.CONCEPTS.version, replacement,
            )  # fmt: skip
    return saved


# ------------------------------------------------------------ flashcards


def gen_flashcards(ctx: GenContext, count: int = 12, replacement: Replacement | None = None) -> int:
    with session_scope() as db:
        existing = [
            f
            for f in db.scalars(
                select(Flashcard.front).where(
                    Flashcard.resource_id == ctx.resource_id,
                    Flashcard.status.notin_([ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED]),
                )
            )
        ]
    per_chunk = _split_count(count, ctx.chunks)
    saved = 0
    for chunk, n in zip(ctx.chunks, per_chunk, strict=True):
        if n <= 0:
            continue
        ctx.progress(f"Writing flashcards, part {chunk.index + 1} of {chunk.total}")
        result = _call(ctx, "flashcards", prompts.FLASHCARDS, chunk, s.FlashcardsOutput, count=n)
        for card in result.data.cards[:n]:
            if any(jaccard(card.front, e) >= 0.85 for e in existing):
                continue
            g, pages = _ground(card.evidence, card.pages, chunk)
            with session_scope() as db:
                item = Flashcard(
                    id=new_id(),
                    resource_id=ctx.resource_id,
                    section_id=ctx.target.section_id,
                    generation_job_id=ctx.job_id,
                    front=card.front,
                    back=card.back,
                    topic_name=card.topic or ctx.target.title,
                    difficulty=card.difficulty,
                    language=ctx.language,
                    source_pages=pages,
                    source_quote=card.evidence,
                    grounding=g.as_dict(),
                    source_text_hash=chunk.text_hash,
                    provider=result.provider,
                    model=result.model,
                    prompt_version=prompts.FLASHCARDS.version,
                    status=ReviewStatus.NEEDS_REVIEW,
                    flagged=g.status in {"ungrounded", "missing"},
                    flag_reason="Evidence not found in the source text."
                    if g.status in {"ungrounded", "missing"}
                    else None,
                    quality={"grounding": g.status},
                )
                db.add(item)
                db.flush()
                _supersede(db, Flashcard, "flashcard", replacement, item)
                add_revision(
                    db, "flashcard", item, "generated" if replacement is None else "regenerated"
                )
            existing.append(card.front)
            saved += 1
    return saved


def _split_count(count: int, chunks: list[SourceChunk]) -> list[int]:
    weights = [max(1, c.token_estimate) for c in chunks]
    total = sum(weights)
    shares = [count * w / total for w in weights]
    result = [int(x) for x in shares]
    remainder = count - sum(result)
    for i in sorted(range(len(shares)), key=lambda i: shares[i] - result[i], reverse=True)[
        :remainder
    ]:
        result[i] += 1
    return result


# ------------------------------------------------------------------ MCQs


@dataclass
class MCQConfig:
    difficulty_counts: dict[str, int]
    types: list[str]
    cognitive_levels: list[str]
    options: int = 4
    language: str = "en"
    cross_check: bool = False

    @classmethod
    def from_payload(cls, data: dict[str, Any], settings: AISettings) -> MCQConfig:
        counts = data.get("difficulty_counts") or {}
        if not counts:
            total = int(data.get("count") or 10)
            counts = {"easy": round(total * 0.3), "hard": round(total * 0.2)}
            counts["medium"] = total - counts["easy"] - counts["hard"]
        counts = {k: max(0, int(v)) for k, v in counts.items() if k in {"easy", "medium", "hard"}}
        return cls(
            difficulty_counts=counts,
            types=list(
                data.get("types")
                or ["conceptual", "recall", "application", "numerical", "analytical"]
            ),
            cognitive_levels=list(
                data.get("cognitive_levels") or ["remember", "understand", "apply", "analyze"]
            ),
            options=int(data.get("options") or 4),
            language=str(data.get("language") or settings.content_language),
            cross_check=bool(data.get("cross_check", settings.ai_cross_check)),
        )

    @property
    def total(self) -> int:
        return sum(self.difficulty_counts.values())


def _difficulty_slots(counts: dict[str, int]) -> list[str]:
    pools = {k: [k] * v for k, v in counts.items() if v > 0}
    slots: list[str] = []
    while any(pools.values()):
        for key in ("easy", "medium", "hard"):
            if pools.get(key):
                slots.append(pools[key].pop())
    return slots


def _existing_questions(db: Session, resource_id: str, section_id: str | None) -> list[str]:
    query = select(MCQ.question).where(
        MCQ.resource_id == resource_id,
        MCQ.status.notin_([ReviewStatus.REJECTED, ReviewStatus.SUPERSEDED]),
    )
    if section_id:
        query = query.where(MCQ.section_id == section_id)
    return list(db.scalars(query))


def gen_mcqs(ctx: GenContext, config: MCQConfig, replacement: Replacement | None = None) -> int:
    if config.total <= 0:
        return 0
    with session_scope() as db:
        existing = _existing_questions(db, ctx.resource_id, ctx.target.section_id)
    slots = _difficulty_slots(config.difficulty_counts)
    batch_size = max(1, ctx.settings.mcq_batch_size)
    batches = [slots[i : i + batch_size] for i in range(0, len(slots), batch_size)]
    weights = _split_count(len(batches), ctx.chunks)
    assignment: list[SourceChunk] = []
    for chunk, n in zip(ctx.chunks, weights, strict=True):
        assignment += [chunk] * n
    saved = 0
    for number, (batch, chunk) in enumerate(zip(batches, assignment, strict=True), start=1):
        ctx.progress(f"Writing MCQ batch {number} of {len(batches)}")
        distribution = ", ".join(
            f"{batch.count(d)} {d}" for d in ("easy", "medium", "hard") if batch.count(d)
        )
        recent = [q[:160] for q in existing[-40:]]
        result = _call(
            ctx, "mcq", prompts.MCQ, chunk, s.MCQOutput,
            count=len(batch), distribution=distribution, types=", ".join(config.types),
            levels=", ".join(config.cognitive_levels), options=config.options,
            language="Urdu" if config.language == "ur" else "English",
            existing=json.dumps(recent, ensure_ascii=False) if recent else "none",
        )  # fmt: skip
        questions = result.data.questions[: len(batch)]
        reviews: dict[int, s.MCQReview] = {}
        if config.cross_check and questions:
            reviews = _cross_check(ctx, chunk, questions)
        for index, q in enumerate(questions):
            if any(jaccard(q.question, e) >= 0.8 for e in existing):
                continue
            saved += _save_mcq(ctx, q, chunk, result, config, reviews.get(index), replacement)
            existing.append(q.question)
    return saved


def _cross_check(
    ctx: GenContext, chunk: SourceChunk, questions: list[s.MCQItem]
) -> dict[int, s.MCQReview]:
    listing = json.dumps(
        [
            {
                "index": i,
                "question": q.question,
                "options": q.options,
                "marked_answer": q.correct_option,
            }
            for i, q in enumerate(questions)
        ],
        ensure_ascii=False,
    )
    try:
        result = _call(
            ctx, "mcq_review", prompts.MCQ_REVIEW, chunk, s.MCQReviewOutput, questions=listing
        )
    except Exception as exc:  # the cross-check is advisory
        logger.warning("MCQ cross-check failed: %s", exc)
        return {}
    return {r.index: r for r in result.data.reviews}


def _save_mcq(
    ctx: GenContext,
    q: s.MCQItem,
    chunk: SourceChunk,
    result: GenerationResult,
    config: MCQConfig,
    review: s.MCQReview | None,
    replacement: Replacement | None,
) -> int:
    g, pages = _ground(q.evidence, q.pages, chunk)
    correct_index = q.correct_index
    draft = MCQDraft(
        question=q.question,
        options=q.options,
        correct_index=correct_index,
        explanation=q.explanation,
        question_type=q.question_type,
        difficulty=q.difficulty,
        calculation=q.calculation,
        answer_value=q.answer_value,
        answer_unit=q.answer_unit,
        grounding_status=g.status,
        grounding_score=g.score,
    )
    report = check_mcq(draft, expected_options=config.options)
    if review is not None:
        report.checks["ai_review"] = review.model_dump()
        if not review.answer_is_correct:
            report.add(
                "ai_review_answer", "error", "AI cross-check disagrees with the marked answer."
            )
        if not review.single_correct_answer:
            report.add(
                "ai_review_multiple", "error", "AI cross-check found more than one correct option."
            )
        if review.ambiguous:
            report.add(
                "ai_review_ambiguous", "warning", "AI cross-check found the wording ambiguous."
            )
        if not review.supported_by_source:
            report.add(
                "ai_review_unsupported",
                "warning",
                "AI cross-check could not find support in the source.",
            )
    errors = [i for i in report.issues if i.severity == "error"]
    with session_scope() as db:
        item = MCQ(
            id=new_id(),
            resource_id=ctx.resource_id,
            section_id=ctx.target.section_id,
            generation_job_id=ctx.job_id,
            question=q.question,
            options=q.options,
            correct_index=min(max(correct_index, 0), max(len(q.options) - 1, 0)),
            explanation=q.explanation,
            difficulty=q.difficulty,
            question_type=q.question_type,
            cognitive_level=q.cognitive_level,
            subject_name=ctx.subject,
            chapter_name=ctx.target.title,
            topic_name=q.topic or ctx.target.title,
            subtopic_name=q.subtopic,
            language=config.language,
            source_pages=pages,
            source_quote=q.evidence,
            grounding=g.as_dict(),
            solution={
                "calculation": q.calculation,
                "answer_value": q.answer_value,
                "answer_unit": q.answer_unit,
            },
            source_text_hash=chunk.text_hash,
            provider=result.provider,
            model=result.model,
            prompt_version=prompts.MCQ.version,
            quality=report.as_dict(),
            quality_score=report.score,
            status=ReviewStatus.NEEDS_REVIEW,
            flagged=bool(errors),
            flag_reason=errors[0].message if errors else None,
        )
        db.add(item)
        db.flush()
        _supersede(db, MCQ, "mcq", replacement, item)
        add_revision(db, "mcq", item, "generated" if replacement is None else "regenerated")
    return 1


# --------------------------------------------------------------- analysis


def analyze_document(
    client: AIClient, resource_id: str, settings: AISettings, job_id: str | None
) -> dict[str, Any]:
    """Document-level analysis from a representative sample of the document."""
    with session_scope() as db:
        resource = db.get(Resource, resource_id)
        if resource is None:
            raise PermanentError("The resource no longer exists.")
        pages = list(
            db.scalars(
                select(DocumentPage)
                .where(DocumentPage.resource_id == resource_id)
                .order_by(DocumentPage.page_number)
            )
        )
        title = resource.title
    texts = {p.page_number: p.best_text for p in pages if p.best_text.strip()}
    if not texts:
        raise PermanentError("The document has no extracted text to analyse.")
    numbers = sorted(texts)
    budget = settings.max_chunk_tokens
    sample_pages = numbers[:8]
    if len(numbers) > 12:
        middle = len(numbers) // 2
        sample_pages += numbers[middle : middle + 3] + numbers[-2:]
    sample = {n: texts[n] for n in sorted(set(sample_pages))}
    chunk = build_chunks(sample, min(sample), max(sample), max_tokens=budget)[0]
    ctx = GenContext(
        client=client, resource_id=resource_id, resource_title=title, subject=None, class_name=None,
        target=Target(None, title, min(sample), max(sample)), chunks=[chunk], job_id=job_id, settings=settings,
    )  # fmt: skip
    result = _call(ctx, "analysis", prompts.ANALYSIS, chunk, s.DocumentAnalysis)
    analysis: s.DocumentAnalysis = result.data
    for item in [*analysis.definitions, *analysis.formulas, *analysis.laws_and_principles]:
        _g, item.pages = _ground(item.evidence, item.pages, chunk)
    return {
        "result": analysis.model_dump(mode="json"),
        "provider": result.provider,
        "model": result.model,
        "prompt_version": prompts.ANALYSIS.version,
        "source_pages": chunk.pages,
    }


GENERATORS: dict[str, Callable[..., int]] = {
    GenerationTask.CHAPTER_SUMMARY: gen_summary,
    GenerationTask.STUDY_NOTES: gen_notes,
    GenerationTask.TOPIC_EXPLANATION: gen_topic_explanation,
    GenerationTask.LEARNING_OBJECTIVES: gen_objectives,
    GenerationTask.DEFINITIONS: gen_definitions,
    GenerationTask.FORMULAS: gen_formulas,
    GenerationTask.CONCEPTS: gen_concepts,
    GenerationTask.REVISION_NOTES: gen_revision,
}
