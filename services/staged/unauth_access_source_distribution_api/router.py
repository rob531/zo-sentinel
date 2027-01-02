"""HTTP surface for unauthenticated-access source distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

from .logic import source_distribution

router = APIRouter(prefix="/api", tags=["unauth"])


class SourceDistributionItem(BaseModel):
    source: str
    rows: int
    servers: int
    unauth_rows: int


class SourceDistributionResponse(BaseModel):
    total_rows: int
    sources: list[SourceDistributionItem]


@router.get(
    "/unauth/source-distribution",
    response_model=SourceDistributionResponse,
)
def get_source_distribution(
    db: Session = Depends(get_session),
) -> SourceDistributionResponse:
    return SourceDistributionResponse(**source_distribution(db))