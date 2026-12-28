"""logic.py -- confidence-band aggregation for vulnerability links."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


BAND_ORDER = ("low", "medium", "high", "very_high")


def get_confidence_bands(db: Session) -> Dict[str, Any]:
    """Return confidence-band counts and aggregate confidence statistics."""
    band_expression = case(
        (VulnLink.match_confidence < 0.25, "low"),
        (VulnLink.match_confidence < 0.50, "medium"),
        (VulnLink.match_confidence < 0.75, "high"),
        else_="very_high",
    )

    rows = db.execute(
        select(
            band_expression.label("band"),
            func.count(VulnLink.id).label("links"),
            func.count(func.distinct(VulnLink.server_id)).label("servers"),
            func.count(func.distinct(VulnLink.advisory_id)).label("advisories"),
            func.min(VulnLink.match_confidence).label("min_confidence"),
            func.max(VulnLink.match_confidence).label("max_confidence"),
        )
        .where(VulnLink.match_confidence.is_not(None))
        .group_by(band_expression)
    ).all()

    by_band = {
        row.band: {
            "band": row.band,
            "min": float(row.min_confidence) if row.min_confidence is not None else None,
            "max": float(row.max_confidence) if row.max_confidence is not None else None,
            "links": int(row.links),
            "servers": int(row.servers),
            "advisories": int(row.advisories),
        }
        for row in rows
    }

    bands = []
    for band in BAND_ORDER:
        bands.append(
            by_band.get(
                band,
                {
                    "band": band,
                    "min": None,
                    "max": None,
                    "links": 0,
                    "servers": 0,
                    "advisories": 0,
                },
            )
        )

    totals = db.execute(
        select(
            func.count(VulnLink.id),
            func.min(VulnLink.match_confidence),
            func.max(VulnLink.match_confidence),
            func.avg(VulnLink.match_confidence),
        )
    ).one()

    null_count = int(
        db.execute(
            select(func.count(VulnLink.id)).where(
                VulnLink.match_confidence.is_(None)
            )
        ).scalar_one()
    )

    return {
        "total_links": int(totals[0]),
        "bands": bands,
        "min_confidence": float(totals[1]) if totals[1] is not None else None,
        "max_confidence": float(totals[2]) if totals[2] is not None else None,
        "avg_confidence": float(totals[3]) if totals[3] is not None else None,
        "null_count": null_count,
    }


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    confidence_column = VulnLink.__table__.columns["match_confidence"]
    original_nullable = confidence_column.nullable
    confidence_column.nullable = True
    try:
        VulnLink.__table__.create(engine)
    finally:
        confidence_column.nullable = original_nullable

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                VulnLink(
                    advisory_id=1,
                    server_id=1,
                    match_basis="cve",
                    match_value="CVE-2025-0001",
                    match_confidence=0.10,
                ),
                VulnLink(
                    advisory_id=2,
                    server_id=2,
                    match_basis="package",
                    match_value="example-package",
                    match_confidence=0.30,
                ),
                VulnLink(
                    advisory_id=3,
                    server_id=3,
                    match_basis="cve",
                    match_value="CVE-2025-0003",
                    match_confidence=0.60,
                ),
                VulnLink(
                    advisory_id=4,
                    server_id=4,
                    match_basis="cve",
                    match_value="CVE-2025-0004",
                    match_confidence=0.90,
                ),
                VulnLink(
                    advisory_id=5,
                    server_id=5,
                    match_basis="package",
                    match_value="another-package",
                    match_confidence=0.20,
                ),
                VulnLink(
                    advisory_id=6,
                    server_id=6,
                    match_basis="manual",
                    match_value="manual-match",
                    match_confidence=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/vuln/links/confidence-bands")
    def confidence_bands_endpoint(db: Session = Depends(get_session)):
        return get_confidence_bands(db)

    with TestClient(that_app) as client:
        response = client.get("/api/vuln/links/confidence-bands")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_links"] == 6
        assert payload["null_count"] == 1
        assert sum(band["links"] for band in payload["bands"]) == 5

    print("PASS")