"""HTTP surface for the server package provenance rollup API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_ecosystem_rollup

router = APIRouter(prefix="/api", tags=["provenance"])


class EcosystemRollup(BaseModel):
    ecosystem: str
    server_count: int
    package_count: int
    version_count: int
    attested_count: int
    attestation_rate: float
    with_repo_url_count: int
    stale_count: int


class EcosystemRollupResponse(BaseModel):
    ecosystems: list[EcosystemRollup]
    total_ecosystems: int
    total_packages: int


@router.get(
    "/provenance/ecosystems",
    response_model=EcosystemRollupResponse,
)
def get_ecosystems(db: Session = Depends(get_session)) -> EcosystemRollupResponse:
    rollups = get_ecosystem_rollup(db)
    ecosystems = [EcosystemRollup.model_validate(row) for row in rollups]
    return EcosystemRollupResponse(
        ecosystems=ecosystems,
        total_ecosystems=len(ecosystems),
        total_packages=sum(row.package_count for row in ecosystems),
    )