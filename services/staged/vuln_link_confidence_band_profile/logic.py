"""logic.py -- the service's data/computation layer (one concern, one file).

Computes vulnerability-link confidence bands using the real application models
and SQLAlchemy session.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


BAND_ORDER = ("none", "low", "medium", "high", "exact")


def confidence_band_profile(db: Session) -> Dict[str, object]:
    """Return confidence-band, server-coverage, and match-basis statistics."""
    band_expression = case(
        (VulnLink.match_confidence.is_(None), "none"),
        (VulnLink.match_confidence <= 0, "none"),
        (VulnLink.match_confidence < 0.4, "low"),
        (VulnLink.match_confidence < 0.7, "medium"),
        (VulnLink.match_confidence < 0.9, "high"),
        else_="exact",
    )

    band_rows = db.execute(
        select(
            band_expression.label("band"),
            func.count(VulnLink.id).label("link_count"),
            func.count(func.distinct(VulnLink.server_id)).label("server_count"),
        )
        .group_by(band_expression)
    ).all()

    band_counts = {
        str(row.band): {
            "link_count": int(row.link_count),
            "server_count": int(row.server_count),
        }
        for row in band_rows
    }

    total_links = sum(values["link_count"] for values in band_counts.values())

    servers_covered = int(
        db.execute(
            select(func.count(func.distinct(VulnLink.server_id)))
        ).scalar_one()
    )

    bands: List[Dict[str, object]] = []
    for band in BAND_ORDER:
        counts = band_counts.get(band, {"link_count": 0, "server_count": 0})
        link_count = int(counts["link_count"])
        pct = float(round((link_count / total_links) * 100, 2)) if total_links else 0.0
        bands.append(
            {
                "band": band,
                "link_count": link_count,
                "server_count": int(counts["server_count"]),
                "pct": pct,
            }
        )

    basis_rows = db.execute(
        select(
            VulnLink.match_basis.label("match_basis"),
            func.count(VulnLink.id).label("link_count"),
        )
        .group_by(VulnLink.match_basis)
        .order_by(VulnLink.match_basis)
    ).all()

    basis_breakdown: List[Dict[str, object]] = [
        {
            "match_basis": row.match_basis if row.match_basis is not None else "unknown",
            "link_count": int(row.link_count),
        }
        for row in basis_rows
    ]

    return {
        "total_links": total_links,
        "servers_covered": servers_covered,
        "bands": bands,
        "basis_breakdown": basis_breakdown,
    }


get_confidence_band_profile = confidence_band_profile
build_confidence_band_profile = confidence_band_profile


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import MetaData, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    test_metadata = MetaData()
    test_links = VulnLink.__table__.to_metadata(test_metadata)
    test_links.columns["match_confidence"].nullable = True
    test_metadata.create_all(engine)

    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    db = TestingSession()

    db.add_all(
        [
            VulnLink(
                id=1,
                advisory_id=1,
                server_id=1,
                match_basis="cpe",
                match_value="cpe:/a:example:one",
                match_confidence=None,
                linked_at=datetime.now(timezone.utc),
            ),
            VulnLink(
                id=2,
                advisory_id=1,
                server_id=2,
                match_basis="version",
                match_value="example-1.2.3",
                match_confidence=0.2,
                linked_at=datetime.now(timezone.utc),
            ),
            VulnLink(
                id=3,
                advisory_id=1,
                server_id=3,
                match_basis="title",
                match_value="Example Product",
                match_confidence=0.5,
                linked_at=datetime.now(timezone.utc),
            ),
            VulnLink(
                id=4,
                advisory_id=1,
                server_id=4,
                match_basis="description",
                match_value="example product description",
                match_confidence=0.8,
                linked_at=datetime.now(timezone.utc),
            ),
            VulnLink(
                id=5,
                advisory_id=1,
                server_id=5,
                match_basis="exact",
                match_value="example-product-1.2.3",
                match_confidence=0.95,
                linked_at=datetime.now(timezone.utc),
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/vuln/links/confidence-bands")
    def confidence_bands(session: Session = Depends(get_session)):
        return confidence_band_profile(session)

    def override_session():
        yield db

    that_app.dependency_overrides[get_session] = override_session

    with TestClient(that_app) as client:
        response = client.get("/api/vuln/links/confidence-bands")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_links"] == 5
        assert payload["servers_covered"] == 5
        assert [band["band"] for band in payload["bands"]] == list(BAND_ORDER)
        assert payload["bands"][0]["link_count"] == 1
        assert sum(band["link_count"] for band in payload["bands"]) == 5
        assert all(isinstance(band["pct"], float) for band in payload["bands"])
        assert sum(item["link_count"] for item in payload["basis_breakdown"]) == 5

    db.close()
    engine.dispose()
    print("PASS")