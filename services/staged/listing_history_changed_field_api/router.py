"""HTTP surface for listing history changed-field distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import changed_field_distribution

router = APIRouter(prefix="/api", tags=["listing-history"])


class FieldTokenCount(BaseModel):
    field: str
    observations: int
    servers: int


class ChangedFieldDistributionResponse(BaseModel):
    total_observations: int
    distinct_field_sets: int
    field_token_counts: list[FieldTokenCount]


@router.get(
    "/listing/changed-field-distribution",
    response_model=ChangedFieldDistributionResponse,
)
def get_changed_field_distribution(
    db: Session = Depends(get_session),
) -> ChangedFieldDistributionResponse:
    return ChangedFieldDistributionResponse(**changed_field_distribution(db))