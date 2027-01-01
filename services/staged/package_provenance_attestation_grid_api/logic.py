"""Logic for the package provenance attestation grid service.

The service reads the authoritative application database through the real
SQLAlchemy models and computes ecosystem/attestation aggregates for the API.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.models import McpPackageProvenance


def get_attestation_grid(db: Session) -> Dict[str, Any]:
    """Return package provenance counts grouped by ecosystem and attestation."""
    has_attestation = case(
        (
            or_(
                McpPackageProvenance.attestation.is_(None),
                func.trim(McpPackageProvenance.attestation) == "",
            ),
            False,
        ),
        else_=True,
    ).label("has_attestation")

    grouped = db.execute(
        select(
            McpPackageProvenance.ecosystem.label("ecosystem"),
            has_attestation,
            func.count().label("rows"),
            func.count(func.distinct(McpPackageProvenance.server_id)).label("servers"),
        )
        .group_by(McpPackageProvenance.ecosystem, has_attestation)
        .order_by(McpPackageProvenance.ecosystem, has_attestation)
    ).all()

    grid: List[Dict[str, Any]] = [
        {
            "ecosystem": ecosystem,
            "has_attestation": bool(attestation_present),
            "rows": int(rows),
            "servers": int(servers),
        }
        for ecosystem, attestation_present, rows, servers in grouped
    ]

    total_rows, total_servers = db.execute(
        select(
            func.count(),
            func.count(func.distinct(McpPackageProvenance.server_id)),
        )
    ).one()

    return {
        "grid": grid,
        "totals": {
            "rows": int(total_rows or 0),
            "servers": int(total_servers or 0),
        },
    }


def build_attestation_grid(db: Session) -> Dict[str, Any]:
    """Alias for callers that use the build_* computation naming convention."""
    return get_attestation_grid(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(test_engine, checkfirst=True)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpPackageProvenance(
                    server_id="server-npm-1",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    attestation=None,
                    listing_url="https://registry.npmjs.org/alpha",
                    repo_url="https://github.com/example/alpha",
                    trail="seed",
                    source="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-npm-2",
                    ecosystem="npm",
                    package="beta",
                    package_version="2.0.0",
                    attestation="",
                    listing_url="https://registry.npmjs.org/beta",
                    repo_url="https://github.com/example/beta",
                    trail="seed",
                    source="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-npm-3",
                    ecosystem="npm",
                    package="gamma",
                    package_version="3.0.0",
                    attestation="signature",
                    listing_url="https://registry.npmjs.org/gamma",
                    repo_url="https://github.com/example/gamma",
                    trail="seed",
                    source="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-pypi-1",
                    ecosystem="pypi",
                    package="delta",
                    package_version="1.1.0",
                    attestation=None,
                    listing_url="https://pypi.org/project/delta",
                    repo_url="https://github.com/example/delta",
                    trail="seed",
                    source="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-pypi-2",
                    ecosystem="pypi",
                    package="epsilon",
                    package_version="2.1.0",
                    attestation="signature",
                    listing_url="https://pypi.org/project/epsilon",
                    repo_url="https://github.com/example/epsilon",
                    trail="seed",
                    source="test",
                    checked_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def test_get_session():
        with TestSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = test_get_session

    @that_app.get("/api/provenance/attestation-grid")
    def attestation_grid_endpoint(db: Session = Depends(get_session)):
        return get_attestation_grid(db)

    with TestClient(that_app) as client:
        response = client.get("/api/provenance/attestation-grid")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["grid"]) >= 3
        npm_without = next(
            cell
            for cell in payload["grid"]
            if cell["ecosystem"] == "npm" and cell["has_attestation"] is False
        )
        assert npm_without["rows"] == 2
        assert payload["totals"]["rows"] == 5
        assert payload["totals"]["servers"] == 5

    print("PASS")