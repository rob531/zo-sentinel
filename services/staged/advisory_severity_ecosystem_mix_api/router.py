"""HTTP surface for advisory severity and ecosystem distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import severity_ecosystem_mix

router = APIRouter(prefix="/api", tags=["vuln-advisories"])


class SeverityEcosystemCell(BaseModel):
    ecosystem: str
    severity: str
    count: int


class SeverityTotal(BaseModel):
    severity: str
    count: int


class EcosystemTotal(BaseModel):
    ecosystem: str
    count: int
    distinct_packages: int


class SeverityEcosystemMixResponse(BaseModel):
    total_advisories: int
    newest_published_at: str | None
    cells: list[SeverityEcosystemCell]
    by_severity: list[SeverityTotal]
    by_ecosystem: list[EcosystemTotal]


@router.get(
    "/vuln-advisories/severity-ecosystem-mix",
    response_model=SeverityEcosystemMixResponse,
)
def get_severity_ecosystem_mix(
    db: Session = Depends(get_session),
) -> SeverityEcosystemMixResponse:
    return severity_ecosystem_mix(db)