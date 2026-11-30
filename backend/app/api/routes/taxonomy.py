from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB
from app.api.serializers import (
    chapter_dict,
    class_dict,
    level_dict,
    resource_type_dict,
    subject_dict,
    tag_dict,
    topic_dict,
)
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.core.ids import new_id
from app.db.models import (
    Chapter,
    ClassLevel,
    EducationLevel,
    Resource,
    ResourceType,
    Subject,
    Tag,
    Topic,
    resource_tags,
    resource_topics,
)

router = APIRouter(prefix="/api/taxonomy", tags=["taxonomy"])


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or new_id()[-8:]


def unique_slug(
    db: Any,
    model: Any,
    base: str,
    *,
    exclude_id: str | None = None,
    scope: dict[str, Any] | None = None,
) -> str:
    slug, n = base, 2
    while True:
        query = select(model.id).where(model.slug == slug)
        for key, value in (scope or {}).items():
            query = query.where(getattr(model, key) == value)
        if exclude_id:
            query = query.where(model.id != exclude_id)
        if db.scalar(query) is None:
            return slug
        slug = f"{base}-{n}"
        n += 1


def _get(db: Any, model: Any, item_id: str, label: str) -> Any:
    item = db.get(model, item_id)
    if item is None:
        raise NotFoundError(f"{label} not found.")
    return item


def _usage(db: Any, column: Any) -> dict[str, int]:
    return {
        str(k): int(v)
        for k, v in db.execute(select(column, func.count()).group_by(column)).all()
        if k
    }


# ------------------------------------------------------------------ models


class LevelIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int = 0


class ClassIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    education_level_id: str | None = None
    grade_number: int | None = Field(default=None, ge=1, le=20)
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int = 0
    is_active: bool = True


class SubjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=24)
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int = 0
    is_active: bool = True


class ChapterIn(BaseModel):
    class_id: str
    subject_id: str
    title: str = Field(min_length=1, max_length=300)
    number: str | None = Field(default=None, max_length=24)
    description: str | None = Field(default=None, max_length=4000)
    sort_order: int = 0


class TopicIn(BaseModel):
    chapter_id: str
    parent_id: str | None = None
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    sort_order: int = 0


class ResourceTypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int = 0


class TagIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


# ------------------------------------------------------------------- tree


@router.get("/tree")
def tree(db: DB) -> dict[str, Any]:
    levels = db.scalars(select(EducationLevel).order_by(EducationLevel.sort_order)).all()
    classes = db.scalars(select(ClassLevel).order_by(ClassLevel.sort_order, ClassLevel.name)).all()
    subjects = db.scalars(select(Subject).order_by(Subject.sort_order, Subject.name)).all()
    chapters = db.scalars(
        select(Chapter).order_by(Chapter.sort_order, Chapter.number, Chapter.title)
    ).all()
    topics = db.scalars(select(Topic).order_by(Topic.sort_order, Topic.title)).all()
    types = db.scalars(
        select(ResourceType).order_by(ResourceType.sort_order, ResourceType.name)
    ).all()
    tags = db.scalars(select(Tag).order_by(Tag.name)).all()
    return {
        "levels": [level_dict(level) for level in levels],
        "classes": [class_dict(c) for c in classes],
        "subjects": [subject_dict(s) for s in subjects],
        "chapters": [chapter_dict(c) for c in chapters],
        "topics": [topic_dict(t) for t in topics],
        "resource_types": [resource_type_dict(t) for t in types],
        "tags": [tag_dict(t) for t in tags],
    }


# ----------------------------------------------------------------- levels


@router.get("/levels")
def list_levels(db: DB) -> dict[str, Any]:
    usage = _usage(db, ClassLevel.education_level_id)
    return {
        "items": [
            {**level_dict(lv), "class_count": usage.get(lv.id, 0)}
            for lv in db.scalars(select(EducationLevel).order_by(EducationLevel.sort_order))
        ]
    }


@router.post("/levels", status_code=201)
def create_level(body: LevelIn, db: DB) -> dict[str, Any]:
    level = EducationLevel(
        id=new_id(), slug=unique_slug(db, EducationLevel, slugify(body.name)), **body.model_dump()
    )
    db.add(level)
    db.flush()
    return level_dict(level)


@router.patch("/levels/{item_id}")
def update_level(item_id: str, body: LevelIn, db: DB) -> dict[str, Any]:
    level = _get(db, EducationLevel, item_id, "Education level")
    for key, value in body.model_dump().items():
        setattr(level, key, value)
    level.slug = unique_slug(db, EducationLevel, slugify(body.name), exclude_id=item_id)
    return level_dict(level)


@router.delete("/levels/{item_id}")
def delete_level(item_id: str, db: DB) -> dict[str, Any]:
    level = _get(db, EducationLevel, item_id, "Education level")
    for cls in db.scalars(select(ClassLevel).where(ClassLevel.education_level_id == item_id)):
        cls.education_level_id = None
    db.delete(level)
    return {"deleted": True}


# ---------------------------------------------------------------- classes


@router.get("/classes")
def list_classes(db: DB) -> dict[str, Any]:
    usage = _usage(db, Resource.class_id)
    chapters = _usage(db, Chapter.class_id)
    rows = db.scalars(select(ClassLevel).order_by(ClassLevel.sort_order, ClassLevel.name)).all()
    return {
        "items": [
            {
                **class_dict(c),
                "resource_count": usage.get(c.id, 0),
                "chapter_count": chapters.get(c.id, 0),
            }
            for c in rows
        ]
    }


@router.post("/classes", status_code=201)
def create_class(body: ClassIn, db: DB) -> dict[str, Any]:
    if body.education_level_id:
        _get(db, EducationLevel, body.education_level_id, "Education level")
    item = ClassLevel(
        id=new_id(), slug=unique_slug(db, ClassLevel, slugify(body.name)), **body.model_dump()
    )
    db.add(item)
    db.flush()
    return class_dict(item)


@router.patch("/classes/{item_id}")
def update_class(item_id: str, body: ClassIn, db: DB) -> dict[str, Any]:
    item = _get(db, ClassLevel, item_id, "Class")
    for key, value in body.model_dump().items():
        setattr(item, key, value)
    item.slug = unique_slug(db, ClassLevel, slugify(body.name), exclude_id=item_id)
    return class_dict(item)


@router.delete("/classes/{item_id}")
def delete_class(item_id: str, db: DB) -> dict[str, Any]:
    item = _get(db, ClassLevel, item_id, "Class")
    if db.scalar(select(func.count()).select_from(Chapter).where(Chapter.class_id == item_id)):
        raise ConflictError("This class has chapters. Delete or move its chapters first.")
    db.delete(item)
    return {"deleted": True}


# --------------------------------------------------------------- subjects


@router.get("/subjects")
def list_subjects(db: DB) -> dict[str, Any]:
    usage = _usage(db, Resource.subject_id)
    chapters = _usage(db, Chapter.subject_id)
    rows = db.scalars(select(Subject).order_by(Subject.sort_order, Subject.name)).all()
    return {
        "items": [
            {
                **subject_dict(s),
                "resource_count": usage.get(s.id, 0),
                "chapter_count": chapters.get(s.id, 0),
            }
            for s in rows
        ]
    }


@router.post("/subjects", status_code=201)
def create_subject(body: SubjectIn, db: DB) -> dict[str, Any]:
    item = Subject(
        id=new_id(),
        slug=unique_slug(db, Subject, slugify(body.name)),
        extra={},
        **body.model_dump(),
    )
    db.add(item)
    db.flush()
    return subject_dict(item)


@router.patch("/subjects/{item_id}")
def update_subject(item_id: str, body: SubjectIn, db: DB) -> dict[str, Any]:
    item = _get(db, Subject, item_id, "Subject")
    for key, value in body.model_dump().items():
        setattr(item, key, value)
    item.slug = unique_slug(db, Subject, slugify(body.name), exclude_id=item_id)
    return subject_dict(item)


@router.delete("/subjects/{item_id}")
def delete_subject(item_id: str, db: DB) -> dict[str, Any]:
    item = _get(db, Subject, item_id, "Subject")
    if db.scalar(select(func.count()).select_from(Chapter).where(Chapter.subject_id == item_id)):
        raise ConflictError("This subject has chapters. Delete or move its chapters first.")
    db.delete(item)
    return {"deleted": True}


# --------------------------------------------------------------- chapters


@router.get("/chapters")
def list_chapters(
    db: DB, class_id: str | None = None, subject_id: str | None = None
) -> dict[str, Any]:
    query = select(Chapter)
    if class_id:
        query = query.where(Chapter.class_id == class_id)
    if subject_id:
        query = query.where(Chapter.subject_id == subject_id)
    topics = _usage(db, Topic.chapter_id)
    usage = _usage(db, Resource.chapter_id)
    rows = db.scalars(query.order_by(Chapter.sort_order, Chapter.number, Chapter.title)).all()
    return {
        "items": [
            {
                **chapter_dict(c, topic_count=topics.get(c.id, 0)),
                "resource_count": usage.get(c.id, 0),
            }
            for c in rows
        ]
    }


@router.post("/chapters", status_code=201)
def create_chapter(body: ChapterIn, db: DB) -> dict[str, Any]:
    _get(db, ClassLevel, body.class_id, "Class")
    _get(db, Subject, body.subject_id, "Subject")
    scope = {"class_id": body.class_id, "subject_id": body.subject_id}
    item = Chapter(
        id=new_id(),
        slug=unique_slug(db, Chapter, slugify(body.title), scope=scope),
        **body.model_dump(),
    )
    db.add(item)
    db.flush()
    return chapter_dict(item, topic_count=0)


@router.patch("/chapters/{item_id}")
def update_chapter(item_id: str, body: ChapterIn, db: DB) -> dict[str, Any]:
    item = _get(db, Chapter, item_id, "Chapter")
    _get(db, ClassLevel, body.class_id, "Class")
    _get(db, Subject, body.subject_id, "Subject")
    for key, value in body.model_dump().items():
        setattr(item, key, value)
    item.slug = unique_slug(
        db,
        Chapter,
        slugify(body.title),
        exclude_id=item_id,
        scope={"class_id": body.class_id, "subject_id": body.subject_id},
    )
    return chapter_dict(item)


@router.delete("/chapters/{item_id}")
def delete_chapter(item_id: str, db: DB) -> dict[str, Any]:
    item = _get(db, Chapter, item_id, "Chapter")
    for resource in db.scalars(select(Resource).where(Resource.chapter_id == item_id)):
        resource.chapter_id = None
    db.delete(item)
    return {"deleted": True}


# ----------------------------------------------------------------- topics


@router.get("/topics")
def list_topics(db: DB, chapter_id: str | None = None) -> dict[str, Any]:
    query = select(Topic)
    if chapter_id:
        query = query.where(Topic.chapter_id == chapter_id)
    usage = {
        str(k): int(v)
        for k, v in db.execute(
            select(resource_topics.c.topic_id, func.count()).group_by(resource_topics.c.topic_id)
        ).all()
    }
    rows = db.scalars(query.order_by(Topic.sort_order, Topic.title)).all()
    return {"items": [{**topic_dict(t), "resource_count": usage.get(t.id, 0)} for t in rows]}


@router.post("/topics", status_code=201)
def create_topic(body: TopicIn, db: DB) -> dict[str, Any]:
    _get(db, Chapter, body.chapter_id, "Chapter")
    if body.parent_id:
        parent = _get(db, Topic, body.parent_id, "Parent topic")
        if parent.chapter_id != body.chapter_id:
            raise ValidationFailed("A subtopic must belong to the same chapter as its parent.")
    item = Topic(id=new_id(), slug=slugify(body.title), **body.model_dump())
    db.add(item)
    db.flush()
    return topic_dict(item)


@router.patch("/topics/{item_id}")
def update_topic(item_id: str, body: TopicIn, db: DB) -> dict[str, Any]:
    item = _get(db, Topic, item_id, "Topic")
    if body.parent_id == item_id:
        raise ValidationFailed("A topic cannot be its own parent.")
    for key, value in body.model_dump().items():
        setattr(item, key, value)
    item.slug = slugify(body.title)
    return topic_dict(item)


@router.delete("/topics/{item_id}")
def delete_topic(item_id: str, db: DB) -> dict[str, Any]:
    db.delete(_get(db, Topic, item_id, "Topic"))
    return {"deleted": True}


# --------------------------------------------------------- resource types


@router.get("/resource-types")
def list_resource_types(db: DB) -> dict[str, Any]:
    usage = _usage(db, Resource.resource_type_id)
    rows = db.scalars(
        select(ResourceType).order_by(ResourceType.sort_order, ResourceType.name)
    ).all()
    return {
        "items": [{**resource_type_dict(t), "resource_count": usage.get(t.id, 0)} for t in rows]
    }


@router.post("/resource-types", status_code=201)
def create_resource_type(body: ResourceTypeIn, db: DB) -> dict[str, Any]:
    item = ResourceType(
        id=new_id(), slug=unique_slug(db, ResourceType, slugify(body.name)), **body.model_dump()
    )
    db.add(item)
    db.flush()
    return resource_type_dict(item)


@router.patch("/resource-types/{item_id}")
def update_resource_type(item_id: str, body: ResourceTypeIn, db: DB) -> dict[str, Any]:
    item = _get(db, ResourceType, item_id, "Resource type")
    for key, value in body.model_dump().items():
        setattr(item, key, value)
    item.slug = unique_slug(db, ResourceType, slugify(body.name), exclude_id=item_id)
    return resource_type_dict(item)


@router.delete("/resource-types/{item_id}")
def delete_resource_type(item_id: str, db: DB) -> dict[str, Any]:
    item = _get(db, ResourceType, item_id, "Resource type")
    for resource in db.scalars(select(Resource).where(Resource.resource_type_id == item_id)):
        resource.resource_type_id = None
    db.delete(item)
    return {"deleted": True}


# ------------------------------------------------------------------- tags


@router.get("/tags")
def list_tags(db: DB) -> dict[str, Any]:
    usage = {
        str(k): int(v)
        for k, v in db.execute(
            select(resource_tags.c.tag_id, func.count()).group_by(resource_tags.c.tag_id)
        ).all()
    }
    rows = db.scalars(select(Tag).order_by(Tag.name)).all()
    return {"items": [{**tag_dict(t), "resource_count": usage.get(t.id, 0)} for t in rows]}


@router.post("/tags", status_code=201)
def create_tag(body: TagIn, db: DB) -> dict[str, Any]:
    slug = slugify(body.name)
    if db.scalar(select(Tag.id).where(Tag.slug == slug)):
        raise ConflictError(f"A tag named '{body.name}' already exists.")
    item = Tag(id=new_id(), slug=slug, name=body.name.strip(), color=body.color)
    db.add(item)
    db.flush()
    return tag_dict(item)


@router.patch("/tags/{item_id}")
def update_tag(item_id: str, body: TagIn, db: DB) -> dict[str, Any]:
    item = _get(db, Tag, item_id, "Tag")
    slug = slugify(body.name)
    if db.scalar(select(Tag.id).where(Tag.slug == slug, Tag.id != item_id)):
        raise ConflictError(f"A tag named '{body.name}' already exists.")
    item.name, item.slug, item.color = body.name.strip(), slug, body.color
    return tag_dict(item)


@router.delete("/tags/{item_id}")
def delete_tag(item_id: str, db: DB) -> dict[str, Any]:
    db.delete(_get(db, Tag, item_id, "Tag"))
    return {"deleted": True}
