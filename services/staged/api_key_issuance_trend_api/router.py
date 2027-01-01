"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import api_key_issuance_trend

router = APIRouter(prefix="/api", tags=["api-key-issuance-trend"])


class IssuanceTrendPoint(BaseModel):
    date: date
    key_count: int
    cumulative: int
    distinct_orgs: int


class IssuanceTrendResponse(BaseModel):
    days: int
    series: list[IssuanceTrendPoint]
    total_keys: int
    distinct_orgs: int


@router.get("/api-keys/issuance-trend", response_model=IssuanceTrendResponse)
def get_api_key_issuance_trend(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> IssuanceTrendResponse:
    result = api_key_issuance_trend(db, days)
    return IssuanceTrendResponse.model_validate(result)