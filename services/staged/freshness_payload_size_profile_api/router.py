"""HTTP surface for the freshness payload-size profile API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat

from .logic import summarise

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfacePayloadProfile(BaseModel):
    surface: str
    rows: int
    avg_bytes: int
    max_bytes: int
    last_computed_at: str | None


class PayloadSizeProfileResponse(BaseModel):
    surfaces: list[SurfacePayloadProfile]
    surface_count: int
    largest_surface: str | None


@router.get("/payload-size-profile", response_model=PayloadSizeProfileResponse)
def get_payload_size_profile(
    surface: str | None = None,
    db: Session = Depends(get_session),
) -> PayloadSizeProfileResponse:
    statement = select(
        FreshnessStat.surface,
        FreshnessStat.payload,
        FreshnessStat.computed_at,
    )
    if surface is not None:
        statement = statement.where(FreshnessStat.surface == surface)

    result = db.execute(statement)
    rows = [
        {
            "surface": row.surface,
            "payload": row.payload,
            "computed_at": row.computed_at,
        }
        for row in result
    ]

    return PayloadSizeProfileResponse(**summarise(rows))