"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import search_servers

router = APIRouter(prefix="/api", tags=["servers"])


class ServerSearchItem(BaseModel):
    server_id: str
    name: Optional[str] = None
    registry_source: Optional[str] = None
    risk_tier: str
    overall_risk: Optional[float] = None
    verdict: Optional[str] = None
    last_assessed: Optional[str] = None


class ServerSearchResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ServerSearchItem]


@router.get("/servers/search", response_model=ServerSearchResponse)
def search_server_registry(
    risk_tier: Optional[str] = None,
    registry_source: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_session),
) -> ServerSearchResponse:
    result = search_servers(
        db,
        risk_tier=risk_tier,
        registry_source=registry_source,
        q=q,
        limit=limit,
        offset=offset,
    )
    return ServerSearchResponse(
        total=result["total"],
        limit=result["limit"],
        offset=result["offset"],
        items=[ServerSearchItem(**item) for item in result["items"]],
    )