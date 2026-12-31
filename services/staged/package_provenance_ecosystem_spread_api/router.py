"""HTTP surface for package provenance ecosystem-spread diagnostics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import ecosystem_spread

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class EcosystemSpreadItem(BaseModel):
    ecosystem: str
    records: int
    distinct_servers: int
    distinct_packages: int
    attested_records: int
    attested_pct: float
    with_repo_url: int
    latest_checked_at: str | None


class UnattestedSample(BaseModel):
    server_id: str
    package: str
    package_version: str | None
    ecosystem: str
    checked_at: str | None


class EcosystemSpreadResponse(BaseModel):
    ecosystem: str | None
    total_records: int
    ecosystems: list[EcosystemSpreadItem]
    unattested_samples: list[UnattestedSample]
    generated_at: str


@router.get("/ecosystem-spread", response_model=EcosystemSpreadResponse)
def get_ecosystem_spread(
    ecosystem: str | None = None,
    attested_only: bool = False,
    db: Session = Depends(get_session),
) -> EcosystemSpreadResponse:
    result = ecosystem_spread(db, ecosystem=ecosystem, attested_only=attested_only)
    return EcosystemSpreadResponse(**result)