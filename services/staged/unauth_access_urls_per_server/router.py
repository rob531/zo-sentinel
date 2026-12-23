"""HTTP surface for unauthenticated-access URL concentration reports."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import urls_per_server

router = APIRouter(
    prefix="/api/reports/unauth-access",
    tags=["unauth-access"],
)


class TopServerResponse(BaseModel):
    server_id: str
    url_count: int
    sources: list[str]
    unauth_flags: list[str]
    last_updated: str | None = None


class UrlsPerServerResponse(BaseModel):
    total_rows: int
    total_servers: int
    buckets: dict[str, int]
    top_servers: list[TopServerResponse]


@router.get(
    "/urls-per-server",
    response_model=UrlsPerServerResponse,
)
def get_urls_per_server(
    db: Session = Depends(get_session),
) -> UrlsPerServerResponse:
    result = urls_per_server(db)
    return UrlsPerServerResponse(**result)