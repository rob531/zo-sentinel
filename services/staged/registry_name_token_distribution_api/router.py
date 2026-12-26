"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_name_token_distribution

router = APIRouter(prefix="/api/registry", tags=["registry"])


class NameTokenDistributionQuery(BaseModel):
    n: int = Field(default=25, ge=1, le=100)


class NameTokenCount(BaseModel):
    token: str
    count: int
    servers: int


class NameTokenDistributionResponse(BaseModel):
    total_servers: int
    distinct_tokens: int
    tokens: list[NameTokenCount]


@router.get(
    "/name-token-distribution",
    response_model=NameTokenDistributionResponse,
)
def get_name_token_distribution_route(
    db: Session = Depends(get_session),
    query: Annotated[NameTokenDistributionQuery, Query()] = NameTokenDistributionQuery(),
) -> NameTokenDistributionResponse:
    result = get_name_token_distribution(db, query.n)
    return NameTokenDistributionResponse(**result)