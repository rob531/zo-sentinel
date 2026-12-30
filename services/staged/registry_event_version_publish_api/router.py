"""HTTP surface for registry event version publish summaries."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import version_publish_summary

router = APIRouter(prefix="/api", tags=["registry-events"])


class RegistryVersionPublish(BaseModel):
    registry_name: str
    version_count: int
    server_count: int
    latest_published_at: str | None
    event_count: int


class VersionPublishResponse(BaseModel):
    days: int
    registry_name: str | None
    registries: list[RegistryVersionPublish]


@router.get(
    "/registry/events/version-publish",
    response_model=VersionPublishResponse,
)
def get_version_publish_summary(
    days: int = Query(default=30, ge=1),
    registry_name: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> VersionPublishResponse:
    summary = version_publish_summary(
        db,
        days=days,
        registry_name=registry_name,
    )
    return VersionPublishResponse(**summary)