"""HTTP surface for the unauthenticated-access URL shape profile."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_url_shape_profile

router = APIRouter(prefix="/api", tags=["unauth-access"])


class UnauthUrlShape(BaseModel):
    host: str
    path_depth: int
    count: int
    servers: int
    sources: list[str]


class UnauthUrlShapeResponse(BaseModel):
    total_rows: int
    shapes: list[UnauthUrlShape]
    by_source: list[dict[str, object]]
    generated_at: str


@router.get(
    "/unauth-access/url-shape",
    response_model=UnauthUrlShapeResponse,
)
def get_unauth_access_url_shape(
    source: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_session),
) -> UnauthUrlShapeResponse:
    return get_url_shape_profile(db, source=source, limit=limit)