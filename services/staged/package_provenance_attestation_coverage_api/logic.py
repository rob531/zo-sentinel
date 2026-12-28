"""logic.py -- package provenance attestation coverage computations."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import and_, case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _ecosystem_label(ecosystem: Optional[str]) -> str:
    return ecosystem or "unknown"


def _normalise_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def attestation_coverage(db: Session) -> Dict[str, Any]:
    """Compute attestation coverage by ecosystem and overall totals."""
    grouped = db.execute(
        select(
            McpPackageProvenance.ecosystem,
            func.count(McpPackageProvenance.id).label("total"),
            func.sum(
                case(
                    (
                        and_(
                            McpPackageProvenance.attestation.is_not(None),
                            func.trim(McpPackageProvenance.attestation) != "",
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("attested"),
            func.count(distinct(McpPackageProvenance.package)).label(
                "distinct_packages"
            ),
        )
        .group_by(McpPackageProvenance.ecosystem)
        .order_by(McpPackageProvenance.ecosystem)
    ).all()

    max_checked_at = db.execute(
        select(func.max(McpPackageProvenance.checked_at))
    ).scalar_one_or_none()

    checked_rows = db.execute(
        select(
            McpPackageProvenance.ecosystem,
            McpPackageProvenance.checked_at,
        )
    ).all()

    ages_by_ecosystem: Dict[str, List[float]] = {}
    if max_checked_at is not None:
        max_timestamp = _normalise_timestamp(max_checked_at)
        for ecosystem, checked_at in checked_rows:
            if checked_at is None:
                continue
            age_days = (
                max_timestamp - _normalise_timestamp(checked_at)
            ).total_seconds() / 86400.0
            ages_by_ecosystem.setdefault(
                _ecosystem_label(ecosystem), []
            ).append(age_days)

    ecosystems: List[Dict[str, Any]] = []
    for ecosystem, total, attested, distinct_packages in grouped:
        label = _ecosystem_label(ecosystem)
        ages = ages_by_ecosystem.get(label, [])
        ecosystems.append(
            {
                "ecosystem": label,
                "total": int(total or 0),
                "attested": int(attested or 0),
                "attested_pct": (
                    round(100.0 * int(attested or 0) / int(total), 2)
                    if total
                    else 0.0
                ),
                "distinct_packages": int(distinct_packages or 0),
                "median_age_days": (
                    float(median(ages)) if ages else None
                ),
            }
        )

    totals_row = db.execute(
        select(
            func.count(McpPackageProvenance.id),
            func.sum(
                case(
                    (
                        and_(
                            McpPackageProvenance.attestation.is_not(None),
                            func.trim(McpPackageProvenance.attestation) != "",
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            func.count(distinct(McpPackageProvenance.server_id)),
        )
    ).one()

    return {
        "ecosystems": ecosystems,
        "totals": {
            "rows": int(totals_row[0] or 0),
            "attested": int(totals_row[1] or 0),
            "servers": int(totals_row[2] or 0),
        },
    }


compute_attestation_coverage = attestation_coverage
get_attestation_coverage = attestation_coverage


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpPackageProvenance(
                    server_id="server-a",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    attestation="sig-a",
                    checked_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-a",
                    ecosystem="npm",
                    package="beta",
                    package_version="2.0.0",
                    attestation="sig-b",
                    checked_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-b",
                    ecosystem="pypi",
                    package="gamma",
                    package_version="3.0.0",
                    attestation="",
                    checked_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-b",
                    ecosystem="pypi",
                    package="delta",
                    package_version="4.0.0",
                    attestation="sig-d",
                    checked_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/provenance/attestation-coverage")
    def coverage(db: Session = Depends(get_session)):
        return attestation_coverage(db)

    response = TestClient(that_app).get(
        "/api/provenance/attestation-coverage"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["ecosystems"]) == 2
    assert sum(row["attested"] for row in payload["ecosystems"]) == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()