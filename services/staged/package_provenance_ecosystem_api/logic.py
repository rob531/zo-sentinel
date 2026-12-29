"""logic.py -- provenance ecosystem aggregation over the real application models."""
from __future__ import annotations

from datetime import datetime
from typing import Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def package_provenance_ecosystem_mix(db: Session) -> Dict[str, object]:
    """Summarize distinct servers, attestation coverage, and latest checks."""
    total_servers = int(
        db.execute(
            select(func.count(func.distinct(McpPackageProvenance.server_id)))
        ).scalar()
        or 0
    )

    rows = db.execute(
        select(
            McpPackageProvenance.ecosystem,
            func.count(func.distinct(McpPackageProvenance.server_id)),
            func.sum(
                case(
                    (
                        func.trim(McpPackageProvenance.attestation) != "",
                        1,
                    ),
                    else_=0,
                )
            ),
            func.count(),
            func.max(McpPackageProvenance.checked_at),
        )
        .group_by(McpPackageProvenance.ecosystem)
        .order_by(McpPackageProvenance.ecosystem)
    ).all()

    ecosystems = []
    for ecosystem, servers, attested_rows, total_rows, latest_checked_at in rows:
        ecosystems.append(
            {
                "ecosystem": ecosystem,
                "servers": int(servers),
                "attestation_ratio": float(attested_rows or 0) / int(total_rows),
                "latest_checked_at": latest_checked_at,
            }
        )

    return {
        "total_servers": total_servers,
        "ecosystems": ecosystems,
    }


provenance_ecosystem_mix = package_provenance_ecosystem_mix
get_provenance_ecosystem_mix = package_provenance_ecosystem_mix
ecosystem_mix = package_provenance_ecosystem_mix
get_ecosystem_mix = package_provenance_ecosystem_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as test_session:
        test_session.add_all(
            [
                McpPackageProvenance(
                    server_id="server-1",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    attestation="sig:one",
                    checked_at=datetime(2025, 1, 1),
                ),
                McpPackageProvenance(
                    server_id="server-2",
                    ecosystem="npm",
                    package="beta",
                    package_version="2.0.0",
                    attestation="sig:two",
                    checked_at=datetime(2025, 1, 2),
                ),
                McpPackageProvenance(
                    server_id="server-3",
                    ecosystem="npm",
                    package="gamma",
                    package_version="3.0.0",
                    checked_at=datetime(2025, 1, 3),
                ),
                McpPackageProvenance(
                    server_id="server-4",
                    ecosystem="pypi",
                    package="delta",
                    package_version="4.0.0",
                    attestation="sig:four",
                    checked_at=datetime(2025, 1, 4),
                ),
                McpPackageProvenance(
                    server_id="server-5",
                    ecosystem="pypi",
                    package="epsilon",
                    package_version="5.0.0",
                    checked_at=datetime(2025, 1, 5),
                ),
            ]
        )
        test_session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/supply-chain/provenance-ecosystem-mix")
    def provenance_ecosystem_mix_endpoint(db: Session = Depends(get_session)):
        return package_provenance_ecosystem_mix(db)

    with TestClient(that_app) as client:
        response = client.get("/api/supply-chain/provenance-ecosystem-mix")
        payload = response.json()
        assert response.status_code == 200
        assert payload["total_servers"] == 5
        counts = {item["ecosystem"]: item["servers"] for item in payload["ecosystems"]}
        assert counts["npm"] == 3
        assert counts["pypi"] == 2

    print("PASS")