"""logic.py -- vuln link match-basis ratio data/computation layer."""

from __future__ import annotations

from typing import Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


def match_basis_ratio(db: Session) -> Dict[str, object]:
    """Summarise how advisory-to-server links are established."""
    group_rows = db.execute(
        select(
            VulnLink.match_basis,
            func.count(),
            func.avg(VulnLink.match_confidence),
            func.count(func.distinct(VulnLink.server_id)),
        )
        .group_by(VulnLink.match_basis)
        .order_by(VulnLink.match_basis)
    ).all()

    by_match_basis: List[Dict[str, object]] = []
    total_links = 0
    for match_basis, count, avg_confidence, distinct_servers in group_rows:
        count = int(count)
        total_links += count
        by_match_basis.append(
            {
                "match_basis": match_basis or "unknown",
                "count": count,
                "avg_match_confidence": float(avg_confidence or 0.0),
                "distinct_servers": int(distinct_servers),
            }
        )

    confidence_values = db.execute(select(VulnLink.match_confidence)).scalars().all()
    band_counts = {"high": 0, "medium": 0, "low": 0}
    low_confidence_links = 0

    for confidence in confidence_values:
        value = float(confidence)
        if value >= 0.8:
            band_counts["high"] += 1
        elif value >= 0.5:
            band_counts["medium"] += 1
        else:
            band_counts["low"] += 1
            low_confidence_links += 1

    return {
        "total_links": total_links,
        "by_match_basis": by_match_basis,
        "low_confidence_links": low_confidence_links,
        "confidence_bands": [
            {"band": band, "count": band_counts[band]}
            for band in ("high", "medium", "low")
        ],
    }


router = APIRouter(prefix="/api")


@router.get("/vuln/links/match-basis-ratio")
def get_match_basis_ratio(db: Session = Depends(get_session)) -> Dict[str, object]:
    return match_basis_ratio(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                VulnLink(
                    advisory_id="advisory-1",
                    server_id="server-1",
                    match_basis="signature",
                    match_value="value-1",
                    match_confidence=0.95,
                ),
                VulnLink(
                    advisory_id="advisory-2",
                    server_id="server-2",
                    match_basis="version",
                    match_value="value-2",
                    match_confidence=0.65,
                ),
                VulnLink(
                    advisory_id="advisory-3",
                    server_id="server-3",
                    match_basis="cpe",
                    match_value="value-3",
                    match_confidence=0.35,
                ),
                VulnLink(
                    advisory_id="advisory-4",
                    server_id="server-1",
                    match_basis="signature",
                    match_value="value-4",
                    match_confidence=0.9,
                ),
                VulnLink(
                    advisory_id="advisory-5",
                    server_id="server-4",
                    match_basis="version",
                    match_value="value-5",
                    match_confidence=0.45,
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()
    local_app.include_router(router)

    def override_get_session():
        with TestingSession() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(local_app).get("/api/vuln/links/match-basis-ratio")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_links"] == 5
    assert any(
        item["band"] == "high" and item["count"] == 2
        for item in payload["confidence_bands"]
    )
    assert payload["low_confidence_links"] == 2
    print("PASS")