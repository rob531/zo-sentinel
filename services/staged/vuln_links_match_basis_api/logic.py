"""Data and computation layer for the vuln-links match-basis API."""

from __future__ import annotations

from datetime import datetime
from typing import Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


def match_basis_summary(
    db: Session, low_confidence_threshold: float = 0.5
) -> Dict[str, object]:
    """Return match-basis counts and confidence statistics for all vuln links."""
    low_confidence = case(
        (VulnLink.match_confidence < low_confidence_threshold, 1),
        else_=0,
    )

    rows = db.execute(
        select(
            VulnLink.match_basis,
            func.count(),
            func.avg(VulnLink.match_confidence),
            func.min(VulnLink.match_confidence),
            func.max(VulnLink.match_confidence),
            func.sum(low_confidence),
        )
        .group_by(VulnLink.match_basis)
        .order_by(VulnLink.match_basis)
    ).all()

    bases = []
    for basis, count, avg_confidence, min_confidence, max_confidence, low_count in rows:
        bases.append(
            {
                "match_basis": basis,
                "link_count": int(count),
                "avg_confidence": (
                    float(avg_confidence) if avg_confidence is not None else None
                ),
                "min_confidence": (
                    float(min_confidence) if min_confidence is not None else None
                ),
                "max_confidence": (
                    float(max_confidence) if max_confidence is not None else None
                ),
                "low_confidence_links": int(low_count or 0),
            }
        )

    return {
        "bases": bases,
        "total_links": sum(int(base["link_count"]) for base in bases),
    }


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/vuln-links/match-basis")
    def read_match_basis(db: Session = Depends(get_session)):
        return match_basis_summary(db)

    with TestSession() as session:
        session.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id=1,
                    server_id=1,
                    match_basis="cpe",
                    match_value="cpe:/a:example:app:1.0",
                    match_confidence=0.9,
                    linked_at=datetime.utcnow(),
                ),
                VulnLink(
                    id=2,
                    advisory_id=2,
                    server_id=1,
                    match_basis="cpe",
                    match_value="cpe:/a:example:app:2.0",
                    match_confidence=0.4,
                    linked_at=datetime.utcnow(),
                ),
                VulnLink(
                    id=3,
                    advisory_id=3,
                    server_id=1,
                    match_basis="version",
                    match_value="1.0",
                    match_confidence=0.8,
                    linked_at=datetime.utcnow(),
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/vuln-links/match-basis")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_links"] == 3
    cpe = next(base for base in payload["bases"] if base["match_basis"] == "cpe")
    assert cpe["link_count"] == 2
    assert cpe["low_confidence_links"] == 1
    print("PASS")