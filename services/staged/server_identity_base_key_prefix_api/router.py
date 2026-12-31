"""HTTP surface for server identity base-key prefix reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import base_key_prefix_report

router = APIRouter(prefix="/api", tags=["identity"])


class BaseKeyPrefixGroupResponse(BaseModel):
    prefix: str
    servers: int
    identity_keys: int
    canonical_ids: int
    classes: list[str]


class BaseKeyPrefixResponse(BaseModel):
    prefix_len: int
    total_servers: int
    distinct_base_keys: int
    distinct_identity_keys: int
    groups: list[BaseKeyPrefixGroupResponse]


@router.get(
    "/identity/base-key-prefix",
    response_model=BaseKeyPrefixResponse,
)
def get_base_key_prefix_report(
    prefix_len: int = Query(default=6, ge=0),
    db: Session = Depends(get_session),
) -> BaseKeyPrefixResponse:
    report = base_key_prefix_report(db, prefix_len)
    return BaseKeyPrefixResponse.model_validate(report)