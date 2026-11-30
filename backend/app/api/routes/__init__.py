from __future__ import annotations

from fastapi import FastAPI

from app.api.routes import (
    auth,
    content,
    dashboard,
    exports,
    files,
    integration,
    jobs,
    resources,
    sections,
    settings,
    taxonomy,
    uploads,
)


def register_routes(app: FastAPI) -> None:
    for module in (
        auth,
        dashboard,
        uploads,
        resources,
        sections,
        files,
        jobs,
        taxonomy,
        content,
        exports,
        settings,
        integration,
    ):
        app.include_router(module.router)
