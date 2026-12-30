"""HTTP surface for the unauthenticated-access flag histogram API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_access_flag_histogram

router = APIRouter(
    prefix="/api/unauth-access",
    tags=["unauth-access"],
)


class FlagBucket(BaseModel):
    flag: str | None
    rows: int
    servers: int


class FlagHistogramResponse(BaseModel):
    buckets: list[FlagBucket]
    total_rows: int
    distinct_servers: int


@router.get("/flag-histogram", response_model=FlagHistogramResponse)
def get_flag_histogram(
    db: Session = Depends(get_session),
) -> FlagHistogramResponse:
    result = unauth_access_flag_histogram(db)
    return FlagHistogramResponse.model_validate(result)