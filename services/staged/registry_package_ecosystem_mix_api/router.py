"""HTTP surface for the registry package ecosystem mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import package_ecosystem_mix

router = APIRouter(
    prefix="/api/registry/package-ecosystem-mix",
    tags=["registry-package-ecosystem-mix"],
)


class TopPackageResponse(BaseModel):
    package: str
    count: int


class EcosystemMixResponse(BaseModel):
    ecosystem: str
    event_count: int
    distinct_servers: int
    distinct_packages: int
    provenance_rows: int
    attested_rows: int
    top_packages: list[TopPackageResponse]


class TotalsResponse(BaseModel):
    events: int
    ecosystems: int


class PackageEcosystemMixResponse(BaseModel):
    ecosystems: list[EcosystemMixResponse]
    totals: TotalsResponse


@router.get("", response_model=PackageEcosystemMixResponse)
def get_package_ecosystem_mix(
    db: Session = Depends(get_session),
) -> PackageEcosystemMixResponse:
    return PackageEcosystemMixResponse.model_validate(package_ecosystem_mix(db))