"""HTTP surface for the vulnerability advisory ecosystem/package mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink

from .logic import compute_ecosystem_package_mix

router = APIRouter(prefix="/api", tags=["advisories"])


class EcosystemSummary(BaseModel):
    ecosystem: str
    advisories: int
    linked_servers: int
    top_package: str


class SeveritySummary(BaseModel):
    severity: str
    count: int


class PackageSummary(BaseModel):
    ecosystem: str
    package: str
    advisories: int
    latest_published_at: str


class EcosystemPackageMixResponse(BaseModel):
    total_advisories: int
    by_ecosystem: list[EcosystemSummary]
    by_severity: list[SeveritySummary]
    packages: list[PackageSummary]


@router.get(
    "/advisories/ecosystem-package-mix",
    response_model=EcosystemPackageMixResponse,
)
def get_ecosystem_package_mix(
    db: Session = Depends(get_session),
) -> EcosystemPackageMixResponse:
    return compute_ecosystem_package_mix(db, 50)