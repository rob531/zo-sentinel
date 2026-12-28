"""logic.py -- package provenance attestation coverage aggregation.

Reads the real application data through the SQLAlchemy session and returns
coverage grouped by ecosystem. An attestation is considered present only when
its value is non-null and non-empty.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


class EcosystemAttestationCoverage(BaseModel):
    """Coverage counts for one package ecosystem."""

    ecosystem: str
    with_attestation: int
    without_attestation: int
    total: int


class AttestationCoverageResponse(BaseModel):
    """Package provenance attestation coverage response."""

    coverage: List[EcosystemAttestationCoverage]
    total_records: int
    generated_at: str


def get_attestation_coverage(
    db: Session,
    ecosystem: Optional[str] = None,
) -> AttestationCoverageResponse:
    """Return package provenance attestation coverage grouped by ecosystem."""
    query = select(
        McpPackageProvenance.ecosystem,
        McpPackageProvenance.attestation,
    )
    if ecosystem is not None:
        query = query.where(McpPackageProvenance.ecosystem == ecosystem)

    rows = db.execute(query).all()
    counts: Dict[str, Dict[str, int]] = {}

    for row in rows:
        ecosystem_name = row.ecosystem or "unknown"
        bucket = counts.setdefault(
            ecosystem_name,
            {"with_attestation": 0, "without_attestation": 0, "total": 0},
        )
        bucket["total"] += 1
        attestation = row.attestation
        if attestation is not None and str(attestation).strip() != "":
            bucket["with_attestation"] += 1
        else:
            bucket["without_attestation"] += 1

    coverage = [
        EcosystemAttestationCoverage(
            ecosystem=ecosystem_name,
            with_attestation=counts[ecosystem_name]["with_attestation"],
            without_attestation=counts[ecosystem_name]["without_attestation"],
            total=counts[ecosystem_name]["total"],
        )
        for ecosystem_name in sorted(counts)
    ]

    return AttestationCoverageResponse(
        coverage=coverage,
        total_records=len(rows),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


def aggregate_attestation_coverage(
    db: Session,
    ecosystem: Optional[str] = None,
) -> AttestationCoverageResponse:
    """Compatibility name for the attestation coverage aggregation."""
    return get_attestation_coverage(db, ecosystem)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    session.add_all(
        [
            McpPackageProvenance(
                server_id="server-1",
                ecosystem="npm",
                package="alpha",
                package_version="1.0.0",
                attestation="sig:abc",
            ),
            McpPackageProvenance(
                server_id="server-1",
                ecosystem="npm",
                package="beta",
                package_version="2.0.0",
                attestation="sig:def",
            ),
            McpPackageProvenance(
                server_id="server-2",
                ecosystem="npm",
                package="gamma",
                package_version="3.0.0",
                attestation="",
            ),
            McpPackageProvenance(
                server_id="server-2",
                ecosystem="pypi",
                package="delta",
                package_version="1.0.0",
                attestation=None,
            ),
            McpPackageProvenance(
                server_id="server-3",
                ecosystem="pypi",
                package="epsilon",
                package_version="2.0.0",
                attestation="sig:ghi",
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()

    def override_get_session():
        yield session

    test_app.dependency_overrides[get_session] = override_get_session

    result = get_attestation_coverage(session)
    assert result.total_records == 5
    assert sum(
        item.with_attestation + item.without_attestation for item in result.coverage
    ) == 5
    print("PASS")