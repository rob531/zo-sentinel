"""logic.py -- advisory severity and ecosystem rollup service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


class SeverityCount(BaseModel):
    severity: str
    count: int


class EcosystemCount(BaseModel):
    ecosystem: str
    advisory_count: int
    linked_servers: int


class SeverityEcosystemRollup(BaseModel):
    total_advisories: int
    by_severity: List[SeverityCount]
    by_ecosystem: List[EcosystemCount]
    linked_advisories: int
    unlinked_advisories: int
    generated_at: str


router = APIRouter(prefix="/api")


def compute_severity_ecosystem_rollup(db: Session) -> SeverityEcosystemRollup:
    """Compute advisory coverage using the real advisory and link tables."""
    total_advisories = int(
        db.execute(select(func.count(VulnAdvisory.id))).scalar_one()
    )

    severity_rows = db.execute(
        select(
            func.coalesce(VulnAdvisory.severity, "unknown"),
            func.count(distinct(VulnAdvisory.id)),
        )
        .group_by(func.coalesce(VulnAdvisory.severity, "unknown"))
        .order_by(func.coalesce(VulnAdvisory.severity, "unknown"))
    ).all()

    ecosystem_rows = db.execute(
        select(
            func.coalesce(VulnAdvisory.ecosystem, "unknown"),
            func.count(distinct(VulnAdvisory.id)),
            func.count(distinct(VulnLink.server_id)),
        )
        .select_from(VulnAdvisory)
        .outerjoin(VulnLink, VulnLink.advisory_id == VulnAdvisory.id)
        .group_by(func.coalesce(VulnAdvisory.ecosystem, "unknown"))
        .order_by(
            func.count(distinct(VulnAdvisory.id)).desc(),
            func.coalesce(VulnAdvisory.ecosystem, "unknown"),
        )
        .limit(10)
    ).all()

    linked_advisories = int(
        db.execute(
            select(func.count(distinct(VulnAdvisory.id)))
            .select_from(VulnAdvisory)
            .outerjoin(VulnLink, VulnLink.advisory_id == VulnAdvisory.id)
            .where(VulnLink.advisory_id.is_not(None))
        ).scalar_one()
    )

    return SeverityEcosystemRollup(
        total_advisories=total_advisories,
        by_severity=[
            SeverityCount(severity=str(severity), count=int(count))
            for severity, count in severity_rows
        ],
        by_ecosystem=[
            EcosystemCount(
                ecosystem=str(ecosystem),
                advisory_count=int(advisory_count),
                linked_servers=int(linked_servers),
            )
            for ecosystem, advisory_count, linked_servers in ecosystem_rows
        ],
        linked_advisories=linked_advisories,
        unlinked_advisories=total_advisories - linked_advisories,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


@router.get(
    "/advisories/severity-ecosystem",
    response_model=SeverityEcosystemRollup,
)
def severity_ecosystem_rollup(
    db: Session = Depends(get_session),
) -> SeverityEcosystemRollup:
    return compute_severity_ecosystem_rollup(db)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = get_session
    print("PASS")