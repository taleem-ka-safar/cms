"""Deterministic markdown rendering of structured AI output (the editable form)."""

from __future__ import annotations

from app.ai import schemas as s


def _pages(pages: list[int]) -> str:
    if not pages:
        return ""
    unique = sorted(set(pages))
    return f" _(p. {', '.join(str(p) for p in unique)})_"


def summary_md(out: s.SummaryOutput) -> str:
    lines = [
        "## Overview",
        "",
        out.overview.strip(),
        "",
        "## Detailed summary",
        "",
        out.detailed_summary.strip(),
    ]
    if out.key_concepts:
        lines += ["", "## Key concepts", ""]
        lines += [f"- **{c.concept}**: {c.explanation}{_pages(c.pages)}" for c in out.key_concepts]
    if out.important_points:
        lines += ["", "## Important points", ""]
        lines += [f"- {p.point}{_pages(p.pages)}" for p in out.important_points]
    return "\n".join(lines).strip() + "\n"


def notes_md(out: s.NotesOutput) -> str:
    lines = [f"# {out.title}", ""]
    for section in out.sections:
        lines += [f"## {section.heading}", "", section.content_markdown.strip(), ""]
        if section.key_points:
            lines += ["**Key points**", ""] + [f"- {p}" for p in section.key_points] + [""]
    return "\n".join(lines).strip() + "\n"


def topic_md(out: s.TopicExplanationOutput) -> str:
    lines = [
        f"# {out.topic}",
        "",
        "## What it is",
        "",
        out.what_it_is.strip(),
        "",
        "## Why it matters",
        "",
        out.why_it_matters.strip(),
        "",
        "## Explanation",
        "",
        out.explanation.strip(),
    ]
    if out.example:
        label = (
            "Example (from the source)"
            if out.example_source == "source"
            else "Example (illustrative)"
        )
        lines += ["", f"## {label}", "", out.example.strip()]
    if out.important_points:
        lines += ["", "## Important points", ""] + [f"- {p}" for p in out.important_points]
    if out.common_mistakes:
        lines += ["", "## Common mistakes", ""] + [f"- {m}" for m in out.common_mistakes]
    return "\n".join(lines).strip() + "\n"


def objectives_md(out: s.ObjectivesOutput) -> str:
    lines = [
        "## Learning objectives",
        "",
        "By the end of this section, students will be able to:",
        "",
    ]
    lines += [
        f"{i}. {o.objective} _({o.bloom_level})_" for i, o in enumerate(out.objectives, start=1)
    ]
    return "\n".join(lines) + "\n"


def revision_md(out: s.RevisionOutput) -> str:
    lines: list[str] = []
    if out.quick_notes:
        lines += ["## Quick revision notes", ""] + [f"- {n}" for n in out.quick_notes] + [""]
    if out.key_facts:
        lines += (
            ["## Key facts", ""] + [f"- {f.point}{_pages(f.pages)}" for f in out.key_facts] + [""]
        )
    if out.checklist:
        lines += ["## Concept checklist", ""] + [f"- [ ] {c}" for c in out.checklist] + [""]
    lines += ["## Revision sheet", "", out.revision_sheet_markdown.strip()]
    return "\n".join(lines).strip() + "\n"
