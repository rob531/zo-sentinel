"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine inclusion. Thin: injects the real Session via
Depends(get_session) and delegates to logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import server_version_distribution

router = APIRouter(
    prefix="/api/handshake/server-version-distribution",
    tags=["handshake"],
)


class ServerVersionCount(BaseModel):
    server_version: str
    count: int


class ServerVersionDistributionResponse(BaseModel):
    total: int
    versions: list[ServerVersionCount]
    unknown_count: int


@router.get(
    "",
    response_model=ServerVersionDistributionResponse,
)
def get_server_version_distribution(
    db: Session = Depends(get_session),
) -> ServerVersionDistributionResponse:
    result = server_version_distribution(db)
    return ServerVersionDistributionResponse(**result)