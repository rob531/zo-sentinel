"""HTTP surface for registry event version-scheme distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import read_version_scheme_distribution

router = APIRouter(prefix="/api", tags=["registry"])


class VersionSchemeDistributionResponse(BaseModel):
    days: int
    registries: list[dict]
    total_publications: int


@router.get(
    "/registry/events/versions",
    response_model=VersionSchemeDistributionResponse,
)
def get_version_scheme_distribution(
    days: int = Query(30),
    registry_name: str | None = Query(None),
    db: Session = Depends(get_session),
) -> VersionSchemeDistributionResponse:
    result = read_version_scheme_distribution(
        db,
        days=days,
        registry_name=registry_name,
    )
    return VersionSchemeDistributionResponse(**result)