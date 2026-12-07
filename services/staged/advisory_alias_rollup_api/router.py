"""HTTP surface for the advisory alias rollup API."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import alias_rollup

router = APIRouter(prefix="/vuln", tags=["vuln"])


class AliasFamilyRollup(BaseModel):
    alias: str
    advisory_count: int


class EcosystemAliasRollup(BaseModel):
    ecosystem: str
    advisory_count: int
    linked_server_count: int
    avg_match_confidence: float | None = None
    top_alias_families: list[AliasFamilyRollup] = []


class AliasRollupResponse(BaseModel):
    ecosystems: list[EcosystemAliasRollup]
    total_advisories: int
    total_links: int
    generated_at: datetime


@router.get("/alias-rollup", response_model=AliasRollupResponse)
def get_alias_rollup(
    db: Session = Depends(get_session),
    ecosystem: str | None = None,
    days: int | None = None,
) -> AliasRollupResponse:
    result = alias_rollup(db, ecosystem=ecosystem, days=days)
    return AliasRollupResponse.model_validate(result)