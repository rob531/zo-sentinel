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
from app.models import VulnAdvisory, VulnLink

from .logic import package_ecosystem_summary

router = APIRouter(
    prefix="/api",
    tags=["advisory-package-ecosystem"],
)


class PackageEcosystemPackage(BaseModel):
    package: str
    advisories: int
    linked_servers: int
    max_severity: str | None


class PackageEcosystem(BaseModel):
    ecosystem: str
    advisories: int
    packages: list[PackageEcosystemPackage]
    top_package: str | None


class PackageEcosystemResponse(BaseModel):
    total_advisories: int
    ecosystems: list[PackageEcosystem]


@router.get(
    "/vuln/advisories/package-ecosystem",
    response_model=PackageEcosystemResponse,
)
def get_package_ecosystem_summary(
    db: Session = Depends(get_session),
) -> PackageEcosystemResponse:
    return PackageEcosystemResponse(**package_ecosystem_summary(db))