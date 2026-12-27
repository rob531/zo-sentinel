"""Data and computation layer for MCP server registry confidence bands."""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BAND_LABELS = (
    "0.0-0.2",
    "0.2-0.4",
    "0.4-0.6",
    "0.6-0.8",
    "0.8-1.0",
    "unscored",
)


def confidence_band_histogram(db: Session) -> Dict[str, object]:
    """Count registry rows by confidence band and risk tier."""
    confidence = McpServerRegistry.confidence
    band = case(
        (confidence.is_(None), "unscored"),
        (and_(confidence >= 0.0, confidence < 0.2), "0.0-0.2"),
        (and_(confidence >= 0.2, confidence < 0.4), "0.2-0.4"),
        (and_(confidence >= 0.4, confidence < 0.6), "0.4-0.6"),
        (and_(confidence >= 0.6, confidence < 0.8), "0.6-0.8"),
        (confidence >= 0.8, "0.8-1.0"),
        else_="unscored",
    )

    rows = db.execute(
        select(
            band.label("band"),
            McpServerRegistry.risk_tier.label("risk_tier"),
            func.count().label("row_count"),
        ).group_by(band, McpServerRegistry.risk_tier)
    ).all()

    counts: Dict[str, int] = {label: 0 for label in BAND_LABELS}
    by_tier: Dict[str, Dict[str, int]] = {
        label: {} for label in BAND_LABELS
    }

    for label, risk_tier, count in rows:
        counts[label] = counts.get(label, 0) + int(count)
        tier_name = risk_tier or "unknown"
        by_tier.setdefault(label, {})[tier_name] = (
            by_tier.setdefault(label, {}).get(tier_name, 0) + int(count)
        )

    bands: List[Dict[str, object]] = [
        {
            "band": label,
            "count": counts[label],
            "by_risk_tier": by_tier[label],
        }
        for label in BAND_LABELS
    ]
    total = sum(counts.values())
    scored = total - counts.get("unscored", 0)

    return {
        "bands": bands,
        "total": total,
        "scored": scored,
    }


def get_confidence_band_data(db: Session) -> Dict[str, object]:
    return confidence_band_histogram(db)


def confidence_band_data(db: Session) -> Dict[str, object]:
    return confidence_band_histogram(db)


def get_confidence_band_summary(db: Session) -> Dict[str, object]:
    return confidence_band_histogram(db)


def get_confidence_band_distribution(db: Session) -> Dict[str, object]:
    return confidence_band_histogram(db)


if __name__ == "__main__":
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
    McpServerRegistry.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="confidence-test-1",
                name="Low confidence server",
                confidence=0.1,
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="confidence-test-2",
                name="Medium confidence server",
                confidence=0.5,
                risk_tier="medium",
            ),
            McpServerRegistry(
                server_id="confidence-test-3",
                name="High confidence server",
                confidence=0.9,
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="confidence-test-4",
                name="Unscored server",
                confidence=None,
                risk_tier="unknown",
            ),
        ]
    )
    testing_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/mcp/registry/confidence-band")
    def confidence_band_endpoint(db: Session = Depends(get_session)):
        return confidence_band_histogram(db)

    def override_get_session():
        yield testing_session

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/mcp/registry/confidence-band")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        bands = {item["band"]: item["count"] for item in payload["bands"]}
        assert bands["unscored"] == 1
        assert bands["0.8-1.0"] == 1

    print("PASS")