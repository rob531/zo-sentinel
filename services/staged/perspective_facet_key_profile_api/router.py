from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import perspective_facet_key_profile

router = APIRouter(
    prefix="/api/perspectives",
    tags=["perspectives"],
)


class PerspectiveFacetKeyProfile(BaseModel):
    perspective_id: str
    name: str
    facet_key_count: int
    facet_value_counts: dict[str, int]
    unknown_facet_keys: list[str]
    event_count: int
    last_event_at: str | None


class PerspectiveFacetKeyProfileResponse(BaseModel):
    perspective_count: int
    perspectives: list[PerspectiveFacetKeyProfile]


@router.get(
    "/facet-key-profile",
    response_model=PerspectiveFacetKeyProfileResponse,
)
def get_perspective_facet_key_profile(
    db: Session = Depends(get_session),
) -> PerspectiveFacetKeyProfileResponse:
    result = perspective_facet_key_profile(db)

    if isinstance(result, dict):
        perspectives = result.get("perspectives", [])
        perspective_count = result.get("perspective_count", len(perspectives))
    else:
        perspectives = result
        perspective_count = len(perspectives)

    normalized = []
    for perspective in perspectives:
        if isinstance(perspective, dict):
            item = dict(perspective)
        else:
            item = perspective.model_dump()

        last_event_at = item.get("last_event_at")
        if hasattr(last_event_at, "isoformat"):
            item["last_event_at"] = last_event_at.isoformat()
        elif last_event_at is not None:
            item["last_event_at"] = str(last_event_at)

        normalized.append(item)

    return PerspectiveFacetKeyProfileResponse(
        perspective_count=perspective_count,
        perspectives=normalized,
    )