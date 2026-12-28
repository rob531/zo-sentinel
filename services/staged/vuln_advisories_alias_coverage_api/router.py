"""HTTP surface for the vulnerability advisory alias-coverage service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

from .logic import alias_coverage

router = APIRouter(
    prefix="/api/vuln/advisories",
    tags=["vuln-advisories"],
)


class AliasCoverageResponse(BaseModel):
    feeds: list[dict]
    generated_at: datetime


@router.get("/alias-coverage", response_model=AliasCoverageResponse)
def get_alias_coverage(
    db: Session = Depends(get_session),
) -> AliasCoverageResponse:
    return AliasCoverageResponse(**alias_coverage(db))