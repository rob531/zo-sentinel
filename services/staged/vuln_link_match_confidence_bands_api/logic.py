"""Query and aggregation logic for vulnerability-link confidence bands."""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


_CONFIDENCE_BANDS = (
    ("0.0-0.2", 0.0, 0.2),
    ("0.2-0.4", 0.2, 0.4),
    ("0.4-0.6", 0.4, 0.6),
    ("0.6-0.8", 0.6, 0.8),
    ("0.8-1.0", 0.8, 1.0),
)


def vuln_link_confidence_bands(db: Session) -> Dict[str, Any]:
    """Profile vulnerability links by matching basis and confidence."""
    total_links, distinct_servers, distinct_advisories = db.execute(
        select(
            func.count(VulnLink.id),
            func.count(func.distinct(VulnLink.server_id)),
            func.count(func.distinct(VulnLink.advisory_id)),
        ).select_from(VulnLink)
    ).one()

    basis_rows = db.execute(
        select(
            VulnLink.match_basis,
            func.count(VulnLink.id),
            func.avg(VulnLink.match_confidence),
            func.min(VulnLink.match_confidence),
            func.max(VulnLink.match_confidence),
        )
        .select_from(VulnLink)
        .group_by(VulnLink.match_basis)
    ).all()

    by_basis = [
        {
            "match_basis": basis or "unknown",
            "count": int(count),
            "avg_confidence": float(avg_confidence),
            "min_confidence": float(min_confidence),
            "max_confidence": float(max_confidence),
        }
        for basis, count, avg_confidence, min_confidence, max_confidence in sorted(
            basis_rows, key=lambda row: row[0] or "unknown"
        )
    ]

    confidence_bands = []
    for index, (label, lower, upper) in enumerate(_CONFIDENCE_BANDS):
        if index == len(_CONFIDENCE_BANDS) - 1:
            condition = and_(
                VulnLink.match_confidence >= lower,
                VulnLink.match_confidence <= upper,
            )
        else:
            condition = and_(
                VulnLink.match_confidence >= lower,
                VulnLink.match_confidence < upper,
            )
        count = int(
            db.execute(
                select(func.count(VulnLink.id))
                .select_from(VulnLink)
                .where(condition)
            ).scalar_one()
        )
        confidence_bands.append(
            {"band": label, "lower": float(lower), "upper": float(upper), "count": count}
        )

    low_confidence_links = int(
        db.execute(
            select(func.count(VulnLink.id))
            .select_from(VulnLink)
            .where(VulnLink.match_confidence < 0.5)
        ).scalar_one()
    )

    return {
        "total_links": int(total_links),
        "by_basis": by_basis,
        "confidence_bands": confidence_bands,
        "low_confidence_links": low_confidence_links,
        "distinct_servers": int(distinct_servers),
        "distinct_advisories": int(distinct_advisories),
    }


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                VulnLink(
                    advisory_id=101,
                    server_id=201,
                    match_basis="package_name",
                    match_value="example-package",
                    match_confidence=0.9,
                ),
                VulnLink(
                    advisory_id=102,
                    server_id=201,
                    match_basis="package_name",
                    match_value="other-package",
                    match_confidence=0.15,
                ),
                VulnLink(
                    advisory_id=101,
                    server_id=202,
                    match_basis="tool_name",
                    match_value="example-tool",
                    match_confidence=0.5,
                ),
                VulnLink(
                    advisory_id=102,
                    server_id=202,
                    match_basis="tool_name",
                    match_value="other-tool",
                    match_confidence=0.75,
                ),
            ]
        )
        session.commit()

        report = vuln_link_confidence_bands(session)

        assert report["total_links"] == 4
        assert len(report["by_basis"]) == 2
        assert report["distinct_servers"] == 2
        assert report["low_confidence_links"] == 1
        assert sum(
            1
            for band in report["confidence_bands"]
            if band["lower"] <= 0.15 < band["upper"]
        ) == 1

    test_app = FastAPI()

    @test_app.get("/api/vuln/links/confidence-bands")
    def confidence_bands_route(db: Session = Depends(get_session)):
        return vuln_link_confidence_bands(db)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/vuln/links/confidence-bands")

    assert response.status_code == 200
    assert set(response.json()) == {
        "total_links",
        "by_basis",
        "confidence_bands",
        "low_confidence_links",
        "distinct_servers",
        "distinct_advisories",
    }
    assert response.json()["total_links"] == 4
    assert len(response.json()["by_basis"]) == 2
    assert response.json()["distinct_servers"] == 2
    assert response.json()["low_confidence_links"] == 1

    print("PASS")