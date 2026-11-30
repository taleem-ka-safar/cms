"""search index and initial taxonomy

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30 01:20:00

FTS5 virtual tables are created on SQLite only (other databases use the LIKE fallback in
app.services.search). Seed data is a starting point: every row is editable or removable
from the Organization pages.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

from app.core.ids import new_id

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEVELS = [
    ("Secondary (SSC / Matric)", "Grades 9-10", [("Grade 9", 9), ("Grade 10", 10)]),
    ("Higher Secondary (HSSC / Intermediate)", "Grades 11-12", [("Grade 11", 11), ("Grade 12", 12)]),
]
SUBJECTS = [
    ("Physics", "PHY"),
    ("Chemistry", "CHE"),
    ("Biology", "BIO"),
    ("Mathematics", "MTH"),
    ("Computer Science", "CS"),
    ("English", "ENG"),
    ("Urdu", "URD"),
    ("Islamiat", "ISL"),
    ("Pakistan Studies", "PST"),
    ("General Science", "GSC"),
]
RESOURCE_TYPES = [
    ("Textbook", "Official or reference textbook chapters"),
    ("Notes", "Teacher or student notes"),
    ("Past Paper", "Board examination papers"),
    ("Question Bank", "Collections of MCQs and questions"),
    ("Worksheet", "Practice sheets and activities"),
    ("Slides", "Presentation slides"),
    ("Image / Diagram", "Diagrams, charts and illustrations"),
    ("Reference", "Other reference material"),
]


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS search_resources USING fts5("
            "resource_id UNINDEXED, title, filename, description, tags, taxonomy, extra, "
            "tokenize = 'unicode61 remove_diacritics 2')"
        )
        op.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS search_pages USING fts5("
            "resource_id UNINDEXED, page_number UNINDEXED, body, "
            "tokenize = 'unicode61 remove_diacritics 2')"
        )

    now = datetime.now(UTC).replace(tzinfo=None)
    levels = sa.table(
        "education_levels",
        sa.column("id", sa.String), sa.column("name", sa.String), sa.column("slug", sa.String),
        sa.column("description", sa.Text), sa.column("sort_order", sa.Integer),
        sa.column("created_at", sa.DateTime), sa.column("updated_at", sa.DateTime),
    )  # fmt: skip
    classes = sa.table(
        "classes",
        sa.column("id", sa.String), sa.column("education_level_id", sa.String), sa.column("name", sa.String),
        sa.column("slug", sa.String), sa.column("grade_number", sa.Integer), sa.column("sort_order", sa.Integer),
        sa.column("is_active", sa.Boolean), sa.column("created_at", sa.DateTime), sa.column("updated_at", sa.DateTime),
    )  # fmt: skip
    subjects = sa.table(
        "subjects",
        sa.column("id", sa.String), sa.column("name", sa.String), sa.column("slug", sa.String),
        sa.column("code", sa.String), sa.column("sort_order", sa.Integer), sa.column("is_active", sa.Boolean),
        sa.column("extra", sa.JSON), sa.column("created_at", sa.DateTime), sa.column("updated_at", sa.DateTime),
    )  # fmt: skip
    types = sa.table(
        "resource_types",
        sa.column("id", sa.String), sa.column("name", sa.String), sa.column("slug", sa.String),
        sa.column("description", sa.Text), sa.column("sort_order", sa.Integer),
        sa.column("created_at", sa.DateTime), sa.column("updated_at", sa.DateTime),
    )  # fmt: skip

    level_rows, class_rows = [], []
    for level_order, (name, description, grades) in enumerate(LEVELS):
        level_id = new_id()
        level_rows.append(
            {"id": level_id, "name": name, "slug": _slug(name), "description": description,
             "sort_order": level_order, "created_at": now, "updated_at": now}
        )  # fmt: skip
        for grade_name, number in grades:
            class_rows.append(
                {"id": new_id(), "education_level_id": level_id, "name": grade_name, "slug": _slug(grade_name),
                 "grade_number": number, "sort_order": number, "is_active": True, "created_at": now, "updated_at": now}
            )  # fmt: skip
    op.bulk_insert(levels, level_rows)
    op.bulk_insert(classes, class_rows)
    op.bulk_insert(
        subjects,
        [
            {"id": new_id(), "name": name, "slug": _slug(name), "code": code, "sort_order": i, "is_active": True,
             "extra": {}, "created_at": now, "updated_at": now}
            for i, (name, code) in enumerate(SUBJECTS)
        ],
    )  # fmt: skip
    op.bulk_insert(
        types,
        [
            {"id": new_id(), "name": name, "slug": _slug(name), "description": description, "sort_order": i,
             "created_at": now, "updated_at": now}
            for i, (name, description) in enumerate(RESOURCE_TYPES)
        ],
    )  # fmt: skip


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TABLE IF EXISTS search_pages")
        op.execute("DROP TABLE IF EXISTS search_resources")
    op.execute("DELETE FROM resource_types")
    op.execute("DELETE FROM subjects")
    op.execute("DELETE FROM classes")
    op.execute("DELETE FROM education_levels")
