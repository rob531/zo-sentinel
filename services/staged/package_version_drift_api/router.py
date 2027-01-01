from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import package_version_drift

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class PackageVersionDriftPackage(BaseModel):
    ecosystem: str
    package: str
    versions: list[str]
    distinct_versions: int
    latest_checked_at: str


class PackageVersionDriftResponse(BaseModel):
    packages_analyzed: int
    multi_version_packages: int
    packages: list[PackageVersionDriftPackage]


@router.get(
    "/package-version-drift",
    response_model=PackageVersionDriftResponse,
)
def get_package_version_drift(
    db: Session = Depends(get_session),
) -> PackageVersionDriftResponse:
    return package_version_drift(db)