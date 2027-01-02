"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_access_mode_reason_rollup

router = APIRouter(
    prefix="/api/unauth-access",
    tags=["unauth-access"],
)


class SourceCount(BaseModel):
    source: str
    count: int


class ReasonRollupValue(BaseModel):
    value: str
    row_count: int
    server_count: int
    top_sources: list[SourceCount]


class ReasonRollupResponse(BaseModel):
    total_rows: int
    values: list[ReasonRollupValue]


@router.get("/reason-rollup", response_model=ReasonRollupResponse)
def get_reason_rollup(
    db: Session = Depends(get_session),
) -> ReasonRollupResponse:
    result = unauth_access_mode_reason_rollup(db)
    return ReasonRollupResponse(**result)