"""Full-text search over resource metadata and page text.

SQLite: FTS5 virtual tables (`search_resources`, `search_pages`) maintained explicitly by
the pipeline and the resource service. Other databases fall back to LIKE matching (a
PostgreSQL tsvector implementation can be added behind the same functions).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.models import DocumentPage, Resource

_TOKEN = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)


def _is_sqlite(db: Session) -> bool:
    return db.get_bind().dialect.name == "sqlite"


def fts_query(user_input: str) -> str | None:
    """Build a safe FTS5 MATCH expression: quoted tokens (AND), prefix match on the last."""
    phrases = re.findall(r'"([^"]+)"', user_input)
    remainder = re.sub(r'"[^"]*"', " ", user_input)
    parts: list[str] = []
    for phrase in phrases:
        tokens = _TOKEN.findall(phrase)
        if tokens:
            parts.append('"' + " ".join(tokens) + '"')
    tokens = _TOKEN.findall(remainder)[:12]
    for i, token in enumerate(tokens):
        quoted = f'"{token}"'
        parts.append(quoted + "*" if i == len(tokens) - 1 and len(token) >= 2 else quoted)
    return " ".join(parts) if parts else None


def index_resource(db: Session, resource: Resource) -> None:
    if not _is_sqlite(db):
        return
    taxonomy = " ".join(
        filter(
            None,
            [
                resource.class_level.name if resource.class_level else None,
                resource.subject.name if resource.subject else None,
                resource.chapter.title if resource.chapter else None,
                resource.resource_type.name if resource.resource_type else None,
                *[t.title for t in resource.topics],
            ],
        )
    )
    analysis = resource.suggestions.get("ai", {}) if isinstance(resource.suggestions, dict) else {}
    extra = " ".join(str(v) for v in analysis.values() if isinstance(v, str))[:4000]
    db.execute(text("DELETE FROM search_resources WHERE resource_id = :rid"), {"rid": resource.id})
    db.execute(
        text(
            "INSERT INTO search_resources (resource_id, title, filename, description, tags, taxonomy, extra) "
            "VALUES (:rid, :title, :filename, :description, :tags, :taxonomy, :extra)"
        ),
        {
            "rid": resource.id,
            "title": resource.title,
            "filename": resource.original_filename,
            "description": resource.description or "",
            "tags": " ".join(t.name for t in resource.tags),
            "taxonomy": taxonomy,
            "extra": extra,
        },
    )


def index_pages(db: Session, resource_id: str, pages: list[DocumentPage]) -> int:
    if not _is_sqlite(db):
        return 0
    db.execute(text("DELETE FROM search_pages WHERE resource_id = :rid"), {"rid": resource_id})
    rows = [
        {"rid": resource_id, "page": page.page_number, "body": page.best_text}
        for page in pages
        if page.best_text.strip()
    ]
    if rows:
        db.execute(
            text(
                "INSERT INTO search_pages (resource_id, page_number, body) VALUES (:rid, :page, :body)"
            ),
            rows,
        )
    return len(rows)


def remove_from_index(db: Session, resource_id: str) -> None:
    if not _is_sqlite(db):
        return
    db.execute(text("DELETE FROM search_resources WHERE resource_id = :rid"), {"rid": resource_id})
    db.execute(text("DELETE FROM search_pages WHERE resource_id = :rid"), {"rid": resource_id})


@dataclass(frozen=True)
class SearchHit:
    resource_id: str
    rank: float


def search_resource_ids(db: Session, query: str, *, limit: int = 2000) -> list[SearchHit]:
    if _is_sqlite(db):
        match = fts_query(query)
        if not match:
            return []
        rows = db.execute(
            text(
                "SELECT resource_id, MIN(rank) AS r FROM ("
                "  SELECT resource_id, bm25(search_resources) * 3 AS rank FROM search_resources"
                "  WHERE search_resources MATCH :q"
                "  UNION ALL"
                "  SELECT resource_id, bm25(search_pages) AS rank FROM search_pages"
                "  WHERE search_pages MATCH :q"
                ") GROUP BY resource_id ORDER BY r LIMIT :limit"
            ),
            {"q": match, "limit": limit},
        ).all()
        return [SearchHit(str(r[0]), float(r[1])) for r in rows]
    like = f"%{query.strip()}%"
    rows = db.execute(
        text(
            "SELECT DISTINCT r.id FROM resources r LEFT JOIN document_pages p ON p.resource_id = r.id "
            "WHERE r.title ILIKE :q OR r.original_filename ILIKE :q OR r.description ILIKE :q "
            "OR p.cleaned_text ILIKE :q OR p.corrected_text ILIKE :q LIMIT :limit"
        ),
        {"q": like, "limit": limit},
    ).all()
    return [SearchHit(str(r[0]), 0.0) for r in rows]


def page_snippets(
    db: Session, query: str, resource_ids: list[str], *, per_resource: int = 2
) -> dict[str, list[dict[str, object]]]:
    if not resource_ids or not _is_sqlite(db):
        return {}
    match = fts_query(query)
    if not match:
        return {}
    # Only generated bind-parameter names are interpolated; values are bound.
    placeholders = ", ".join(f":r{i}" for i in range(len(resource_ids)))
    params: dict[str, object] = {f"r{i}": rid for i, rid in enumerate(resource_ids)}
    params["q"] = match
    sql = (
        "SELECT resource_id, page_number, snippet(search_pages, 2, '[[', ']]', '…', 14) AS snip, "  # noqa: S608
        "bm25(search_pages) AS rank FROM search_pages "
        "WHERE search_pages MATCH :q AND resource_id IN (" + placeholders + ") ORDER BY rank"
    )
    rows = db.execute(text(sql), params).all()
    result: dict[str, list[dict[str, object]]] = {}
    for rid, page, snip, _rank in rows:
        bucket = result.setdefault(str(rid), [])
        if len(bucket) < per_resource:
            bucket.append({"page": int(page), "snippet": str(snip)})
    return result


def search_within_resource(
    db: Session, resource_id: str, query: str, *, limit: int = 50
) -> list[dict[str, object]]:
    if not _is_sqlite(db):
        return []
    match = fts_query(query)
    if not match:
        return []
    rows = db.execute(
        text(
            "SELECT page_number, snippet(search_pages, 2, '[[', ']]', '…', 18) FROM search_pages "
            "WHERE search_pages MATCH :q AND resource_id = :rid ORDER BY bm25(search_pages) LIMIT :limit"
        ),
        {"q": match, "rid": resource_id, "limit": limit},
    ).all()
    return [{"page": int(r[0]), "snippet": str(r[1])} for r in rows]
