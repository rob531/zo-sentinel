"""HTTP surface for API key label cardinality reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import label_cardinality

router = APIRouter(prefix="/api", tags=["api-keys-label-cardinality-api"])


class LabelCardinality(BaseModel):
    label: str
    key_count: int
    org_count: int
    first_created_at: object | None = None
    last_created_at: object | None = None


class LabelCardinalityResponse(BaseModel):
    labels: list[LabelCardinality]
    total_labels: int
    total_keys: int
    distinct_labels: int
    top_labels: list[LabelCardinality]


@router.get(
    "/api-keys/label-cardinality",
    response_model=LabelCardinalityResponse,
)
def get_label_cardinality(
    db: Session = Depends(get_session),
) -> LabelCardinalityResponse:
    rows = label_cardinality(db)
    labels = [LabelCardinality.model_validate(row) for row in rows]
    labels.sort(key=lambda item: (-item.key_count, item.label))

    return LabelCardinalityResponse(
        labels=labels,
        total_labels=len(labels),
        total_keys=sum(item.key_count for item in labels),
        distinct_labels=len({item.label for item in labels}),
        top_labels=labels[:25],
    )