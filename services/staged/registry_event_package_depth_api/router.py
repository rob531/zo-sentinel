"""HTTP surface for registry package-depth reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import registry_package_depth

router = APIRouter(prefix="/api/registry", tags=["registry"])


class TopPackageResponse(BaseModel):
    package: str
    event_count: int


class RegistryEcosystemDepthResponse(BaseModel):
    ecosystem: str
    package_count: int
    server_count: int
    event_count: int
    registries: int
    top_packages: list[TopPackageResponse]


class RegistryPackageDepthResponse(BaseModel):
    ecosystems: list[RegistryEcosystemDepthResponse]
    total_ecosystems: int


@router.get("/package-depth", response_model=RegistryPackageDepthResponse)
def get_registry_package_depth(
    db: Session = Depends(get_session),
    ecosystem: str | None = Query(default=None),
) -> RegistryPackageDepthResponse:
    result = registry_package_depth(db, ecosystem or None)
    return RegistryPackageDepthResponse(**result)