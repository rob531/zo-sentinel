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

from .logic import duplicate_alias_report

router = APIRouter(prefix="/api/vuln/aliases", tags=["vuln"])


class DuplicateAlias(BaseModel):
    alias: str
    advisory_ids: list[int]
    count: int


class DuplicateAliasesResponse(BaseModel):
    total_aliases: int
    duplicate_aliases: list[DuplicateAlias]
    orphan_aliases: int


@router.get("/duplicates", response_model=DuplicateAliasesResponse)
def get_duplicate_aliases(
    db: Session = Depends(get_session),
) -> DuplicateAliasesResponse:
    report = duplicate_alias_report(db)
    return DuplicateAliasesResponse(**report)