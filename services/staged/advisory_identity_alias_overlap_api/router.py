"""HTTP surface for advisory CVE alias-overlap reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import alias_overlap

router = APIRouter(prefix="/api", tags=["advisories"])


class SharedAlias(BaseModel):
    alias: str
    count: int
    advisory_ids: list[str]


class AliasOverlapResponse(BaseModel):
    advisory_count: int
    advisories_with_aliases: int
    distinct_alias_count: int
    shared_aliases: list[SharedAlias]


@router.get("/vulns/alias-overlap", response_model=AliasOverlapResponse)
def get_alias_overlap(db: Session = Depends(get_session)) -> AliasOverlapResponse:
    return AliasOverlapResponse(**alias_overlap(db))