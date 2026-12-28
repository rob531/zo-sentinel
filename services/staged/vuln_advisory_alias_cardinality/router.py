"""HTTP surface for advisory alias cardinality analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import advisory_alias_cardinality

router = APIRouter(prefix="/api", tags=["vuln"])


class AliasCardinalityBucket(BaseModel):
    bucket: str
    count: int


class FeedAliasCardinality(BaseModel):
    feed: str
    buckets: list[AliasCardinalityBucket]
    distinct_aliases: int
    advisories: int


class AdvisoryAliasCardinalityResponse(BaseModel):
    feeds: list[FeedAliasCardinality]


@router.get(
    "/vuln/advisory-alias-cardinality",
    response_model=AdvisoryAliasCardinalityResponse,
)
def get_advisory_alias_cardinality(
    db: Session = Depends(get_session),
) -> AdvisoryAliasCardinalityResponse:
    result = advisory_alias_cardinality(db)
    return AdvisoryAliasCardinalityResponse.model_validate(result)