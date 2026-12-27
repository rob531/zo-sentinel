"""logic.py -- package provenance ecosystem aggregation over the real app models."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def ecosystem_mix(db: Session) -> Dict[str, Any]:
    """Aggregate package provenance records by ecosystem."""
    rows = db.execute(
        select(
            McpPackageProvenance.ecosystem.label("ecosystem"),
            func.count(McpPackageProvenance.id).label("provenance_count"),
            func.count(func.distinct(McpPackageProvenance.server_id)).label(
                "distinct_servers"
            ),
            func.count(func.distinct(McpPackageProvenance.package)).label(
                "distinct_packages"
            ),
            func.sum(
                case(
                    (
                        and_(
                            McpPackageProvenance.attestation.is_not(None),
                            McpPackageProvenance.attestation != "",
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("attested_count"),
            func.max(McpPackageProvenance.checked_at).label("latest_checked_at"),
        ).group_by(McpPackageProvenance.ecosystem)
    ).all()

    ecosystems = [
        {
            "ecosystem": ecosystem or "unknown",
            "provenance_count": int(provenance_count),
            "distinct_servers": int(distinct_servers),
            "distinct_packages": int(distinct_packages),
            "attested_count": int(attested_count or 0),
            "latest_checked_at": latest_checked_at,
        }
        for ecosystem, provenance_count, distinct_servers, distinct_packages,
        attested_count, latest_checked_at in rows
    ]

    total_provenance = int(
        db.execute(
            select(func.count(McpPackageProvenance.id))
        ).scalar_one()
    )

    return {
        "ecosystems": ecosystems,
        "total_provenance": total_provenance,
        "ecosystems_count": len(ecosystems),
    }


get_ecosystem_mix = ecosystem_mix
ecosystem_mix_summary = ecosystem_mix


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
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

    self_test_app = FastAPI()

    @self_test_app.get("/api/provenance/ecosystem-mix")
    def ecosystem_mix_route(db: Session = Depends(get_session)):
        return ecosystem_mix(db)

    def override_session():
        with SessionLocal() as db:
            yield db

    self_test_app.dependency_overrides[get_session] = override_session

    with SessionLocal() as db:
        db.add_all(
            [
                McpPackageProvenance(
                    server_id="server-1",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    attestation="attested",
                    checked_at=datetime(2025, 1, 1),
                ),
                McpPackageProvenance(
                    server_id="server-2",
                    ecosystem="npm",
                    package="beta",
                    package_version="2.0.0",
                    attestation="attested",
                    checked_at=datetime(2025, 1, 2),
                ),
                McpPackageProvenance(
                    server_id="server-3",
                    ecosystem="pypi",
                    package="gamma",
                    package_version="3.0.0",
                    attestation="attested",
                    checked_at=datetime(2025, 1, 3),
                ),
                McpPackageProvenance(
                    server_id="server-4",
                    ecosystem="pypi",
                    package="delta",
                    package_version="4.0.0",
                    checked_at=datetime(2025, 1, 4),
                ),
            ]
        )
        db.commit()

    response = TestClient(self_test_app).get("/api/provenance/ecosystem-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ecosystems_count"] == 2
    assert payload["total_provenance"] == 4
    npm = next(item for item in payload["ecosystems"] if item["ecosystem"] == "npm")
    assert npm["provenance_count"] == 2
    assert npm["attested_count"] == 2
    print("PASS")