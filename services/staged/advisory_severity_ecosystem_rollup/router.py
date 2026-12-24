"""HTTP surface for the advisory severity and ecosystem rollup service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import severity_ecosystem_rollup

router = APIRouter(prefix="/api", tags=["advisories"])


class SeverityCount(BaseModel):
    severity: str
    count: int


class EcosystemCount(BaseModel):
    ecosystem: str
    advisory_count: int
    linked_servers: int


class SeverityEcosystemResponse(BaseModel):
    total_advisories: int
    by_severity: list[SeverityCount]
    by_ecosystem: list[EcosystemCount]
    linked_advisories: int
    unlinked_advisories: int
    generated_at: datetime


@router.get(
    "/advisories/severity-ecosystem",
    response_model=SeverityEcosystemResponse,
)
def get_severity_ecosystem_rollup(
    db: Session = Depends(get_session),
) -> SeverityEcosystemResponse:
    return severity_ecosystem_rollup(db)


if __name__ == "__main__":
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)
    print("PASS")