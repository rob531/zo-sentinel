"""HTTP surface for server identity base-key coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import base_key_coverage

router = APIRouter(prefix="/api/server-identity", tags=["server-identity"])


class IdentityClassCoverage(BaseModel):
    identity_class: str
    servers: int


class BaseKeyFanout(BaseModel):
    base_key: str
    canonical_count: int
    servers: int


class BaseKeyCoverageResponse(BaseModel):
    classes: list[IdentityClassCoverage]
    fanout: list[BaseKeyFanout]
    unresolved: int
    total_servers: int


@router.get("/base-key-coverage", response_model=BaseKeyCoverageResponse)
def get_base_key_coverage(db: Session = Depends(get_session)) -> BaseKeyCoverageResponse:
    return BaseKeyCoverageResponse.model_validate(base_key_coverage(db))