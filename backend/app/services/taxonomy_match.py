"""Map free-text classification suggestions onto taxonomy records by name."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ClassLevel, ResourceType, Subject


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _grade_number(value: str) -> int | None:
    match = re.search(r"\b(9|10|11|12)\b", value)
    if match:
        return int(match.group(1))
    roman = {"ix": 9, "x": 10, "xi": 11, "xii": 12}
    for token in _norm(value).split():
        if token in roman:
            return roman[token]
    return None


def match_subject(db: Session, name: str | None) -> Subject | None:
    if not name:
        return None
    target = _norm(name)
    for subject in db.scalars(select(Subject).where(Subject.is_active.is_(True))):
        if _norm(subject.name) == target or (subject.code and _norm(subject.code) == target):
            return subject
    for subject in db.scalars(select(Subject).where(Subject.is_active.is_(True))):
        if target and (target in _norm(subject.name) or _norm(subject.name) in target):
            return subject
    return None


def match_class(db: Session, name: str | None) -> ClassLevel | None:
    if not name:
        return None
    grade = _grade_number(name)
    classes = list(db.scalars(select(ClassLevel).where(ClassLevel.is_active.is_(True))))
    if grade is not None:
        for cls in classes:
            if cls.grade_number == grade:
                return cls
    target = _norm(name)
    return next((c for c in classes if _norm(c.name) == target), None)


def match_resource_type(db: Session, name: str | None) -> ResourceType | None:
    if not name:
        return None
    target = _norm(name)
    types = list(db.scalars(select(ResourceType)))
    exact = next((t for t in types if _norm(t.name) == target), None)
    if exact:
        return exact
    return next((t for t in types if target.split()[0] in _norm(t.name)), None) if target else None


def match_suggestions(db: Session, suggestions: dict[str, Any]) -> dict[str, Any]:
    """Attach matching taxonomy ids (`match_id`, `match_name`) to suggestion dicts."""
    matchers = {
        "subject": match_subject,
        "class": match_class,
        "resource_type": match_resource_type,
    }
    result: dict[str, Any] = {}
    for key, suggestion in suggestions.items():
        if not isinstance(suggestion, dict):
            continue
        entry = dict(suggestion)
        matcher = matchers.get(key)
        record = matcher(db, str(entry.get("value") or "")) if matcher else None
        if record is not None:
            entry["match_id"] = record.id
            entry["match_name"] = getattr(record, "name", None)
        result[key] = entry
    return result
