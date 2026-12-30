"""HTTP surface for package provenance attestation rollups."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import attestation_rollup

router = APIRouter(
    prefix="/api",
    tags=["mcp_package_provenance_attestation_rollup_api"],
)


class EcosystemRollup(BaseModel):
    ecosystem: str
    rows: int
    distinct_packages: int
    attested_rows: int
    repo_url_rows: int
    last_checked_at: str | None


class AttestationRollupResponse(BaseModel):
    total_rows: int
    ecosystems: list[EcosystemRollup]


def _as_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


@router.get(
    "/provenance/attestation-rollup",
    response_model=AttestationRollupResponse,
)
def get_attestation_rollup(
    db: Session = Depends(get_session),
) -> AttestationRollupResponse:
    result = attestation_rollup(db)

    if isinstance(result, dict):
        total_rows = int(result.get("total_rows", 0))
        buckets = result.get("ecosystems", [])
    else:
        buckets = result
        total_rows = sum(int(bucket["rows"]) for bucket in buckets)

    ecosystems = [
        EcosystemRollup(
            ecosystem=str(bucket["ecosystem"]),
            rows=int(bucket["rows"]),
            distinct_packages=int(bucket["distinct_packages"]),
            attested_rows=int(bucket["attested_rows"]),
            repo_url_rows=int(bucket["repo_url_rows"]),
            last_checked_at=_as_timestamp(bucket.get("last_checked_at")),
        )
        for bucket in buckets
    ]
    ecosystems.sort(key=lambda bucket: (-bucket.rows, bucket.ecosystem))

    return AttestationRollupResponse(
        total_rows=total_rows,
        ecosystems=ecosystems,
    )