"""FastAPI computation layer for vulnerability-link confidence bands."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


class ConfidenceBand(BaseModel):
    band: str
    link_count: int
    server_count: int


class MatchBasisCount(BaseModel):
    match_basis: str
    link_count: int


class ConfidenceBandResponse(BaseModel):
    bands: List[ConfidenceBand]
    by_basis: List[MatchBasisCount]
    total_links: int
    total_servers: int
    generated_at: datetime


BAND_LABELS = (
    "0.0-0.25",
    "0.25-0.5",
    "0.5-0.75",
    "0.75-1.0",
)


def build_confidence_band_report(db: Session) -> Dict[str, object]:
    """Build the confidence-band report from the real vuln_links table."""
    bucket = case(
        (VulnLink.match_confidence < 0.25, "0.0-0.25"),
        (VulnLink.match_confidence < 0.5, "0.25-0.5"),
        (VulnLink.match_confidence < 0.75, "0.5-0.75"),
        else_="0.75-1.0",
    )

    band_rows = db.execute(
        select(
            bucket.label("band"),
            func.count(VulnLink.id).label("link_count"),
            func.count(func.distinct(VulnLink.server_id)).label("server_count"),
        ).group_by(bucket)
    ).all()

    band_counts = {
        label: {"link_count": 0, "server_count": 0}
        for label in BAND_LABELS
    }
    for band, link_count, server_count in band_rows:
        band_counts.setdefault(
            str(band),
            {"link_count": 0, "server_count": 0},
        )
        band_counts[str(band)] = {
            "link_count": int(link_count),
            "server_count": int(server_count),
        }

    basis_rows = db.execute(
        select(VulnLink.match_basis, func.count(VulnLink.id))
        .group_by(VulnLink.match_basis)
        .order_by(VulnLink.match_basis)
    ).all()

    totals = db.execute(
        select(
            func.count(VulnLink.id),
            func.count(func.distinct(VulnLink.server_id)),
        )
    ).one()

    return {
        "bands": [
            {
                "band": label,
                "link_count": band_counts[label]["link_count"],
                "server_count": band_counts[label]["server_count"],
            }
            for label in BAND_LABELS
        ],
        "by_basis": [
            {
                "match_basis": basis or "unknown",
                "link_count": int(link_count),
            }
            for basis, link_count in basis_rows
        ],
        "total_links": int(totals[0]),
        "total_servers": int(totals[1]),
        "generated_at": datetime.now(timezone.utc),
    }


router = APIRouter(prefix="/api")


@router.get(
    "/vuln/links/confidence-bands",
    response_model=ConfidenceBandResponse,
)
def confidence_bands(db: Session = Depends(get_session)) -> Dict[str, object]:
    return build_confidence_band_report(db)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        test_db.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id=101,
                    server_id=1,
                    match_basis="exact",
                    match_value="CVE-2025-0001",
                    match_confidence=0.1,
                ),
                VulnLink(
                    id=2,
                    advisory_id=101,
                    server_id=2,
                    match_basis="version",
                    match_value="CVE-2025-0002",
                    match_confidence=0.4,
                ),
                VulnLink(
                    id=3,
                    advisory_id=102,
                    server_id=3,
                    match_basis="exact",
                    match_value="CVE-2025-0003",
                    match_confidence=0.9,
                ),
                VulnLink(
                    id=4,
                    advisory_id=102,
                    server_id=4,
                    match_basis="version",
                    match_value="CVE-2025-0004",
                    match_confidence=0.4,
                ),
                VulnLink(
                    id=5,
                    advisory_id=103,
                    server_id=1,
                    match_basis="exact",
                    match_value="CVE-2025-0005",
                    match_confidence=0.9,
                ),
                VulnLink(
                    id=6,
                    advisory_id=103,
                    server_id=2,
                    match_basis="version",
                    match_value="CVE-2025-0006",
                    match_confidence=0.1,
                ),
            ]
        )
        test_db.commit()

        that_app = FastAPI()
        that_app.include_router(router)

        def override_get_session():
            yield test_db

        that_app.dependency_overrides[get_session] = override_get_session

        with TestClient(that_app) as client:
            response = client.get("/api/vuln/links/confidence-bands")
            assert response.status_code == 200
            payload = response.json()
            assert len(payload["bands"]) == 4
            assert payload["total_links"] == 6
            assert payload["total_servers"] == 4
            assert payload["by_basis"]
            assert sum(item["link_count"] for item in payload["by_basis"]) == 6

    print("PASS")