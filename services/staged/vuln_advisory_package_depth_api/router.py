"""HTTP surface for advisory package-depth analytics."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import advisory_package_depth

router = APIRouter(prefix="/api", tags=["vuln"])


class EcosystemPackageDepth(BaseModel):
    ecosystem: str
    advisories: int
    distinct_packages: int
    feeds: int
    alias_coverage: float
    advisories_per_package: float


class AdvisoryPackageDepthResponse(BaseModel):
    total: int
    ecosystems: list[EcosystemPackageDepth]


@router.get(
    "/vuln/advisory-package-depth",
    response_model=AdvisoryPackageDepthResponse,
)
def get_advisory_package_depth(
    db: Session = Depends(get_session),
) -> AdvisoryPackageDepthResponse:
    result: Any = advisory_package_depth(db)

    if isinstance(result, dict):
        ecosystems = result.get("ecosystems", [])
        total = result.get("total", sum(item["advisories"] for item in ecosystems))
    elif (
        isinstance(result, tuple)
        and len(result) == 2
        and isinstance(result[1], list)
    ):
        total, ecosystems = result
    else:
        ecosystems = result
        total = sum(item["advisories"] for item in ecosystems)

    return AdvisoryPackageDepthResponse(total=total, ecosystems=ecosystems)