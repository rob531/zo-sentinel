"""HTTP surface for vulnerability advisory alias-depth analytics."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import advisory_alias_depth

router = APIRouter(
    prefix="/api/vuln",
    tags=["vuln"],
)


class EcosystemAliasDepth(BaseModel):
    ecosystem: str
    advisories: int
    avg_aliases: float
    max_aliases: int
    no_alias_count: int


class SeverityIdentityDepth(BaseModel):
    severity: str
    advisories: int
    avg_identities: float


class AdvisoryAliasDepthResponse(BaseModel):
    total: int
    by_ecosystem: list[EcosystemAliasDepth]
    by_severity: list[SeverityIdentityDepth]
    generated_at: datetime


@router.get(
    "/advisory-alias-depth",
    response_model=AdvisoryAliasDepthResponse,
)
def get_advisory_alias_depth(
    db: Session = Depends(get_session),
) -> AdvisoryAliasDepthResponse:
    return AdvisoryAliasDepthResponse(**advisory_alias_depth(db))