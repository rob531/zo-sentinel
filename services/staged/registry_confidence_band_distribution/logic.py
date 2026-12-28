"""Logic for the registry confidence-band distribution service."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = (
    ("[0,0.2)", 0.0, 0.2),
    ("[0.2,0.4)", 0.2, 0.4),
    ("[0.4,0.6)", 0.4, 0.6),
    ("[0.6,0.8)", 0.6, 0.8),
    ("[0.8,1.0]", 0.8, 1.0),
)


def _band_for(value: float) -> int:
    if value < 0.2:
        return 0
    if value < 0.4:
        return 1
    if value < 0.6:
        return 2
    if value < 0.8:
        return 3
    return 4


def confidence_band_distribution(db: Session) -> Dict[str, Any]:
    """Compute confidence bands and risk-tier counts for the registry."""
    rows = db.execute(
        select(
            McpServerRegistry.confidence,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            func.count(),
        ).group_by(
            McpServerRegistry.confidence,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
        )
    ).all()

    bands = [
        {
            "band": band,
            "lo": lo,
            "hi": hi,
            "count": 0,
            "tiers": {},
        }
        for band, lo, hi in _BANDS
    ]
    null_band = {
        "band": "null",
        "lo": None,
        "hi": None,
        "count": 0,
        "tiers": {},
    }

    total = 0
    null_count = 0

    for confidence, _verdict, risk_tier, count in rows:
        count = int(count)
        total += count
        tier = risk_tier or "unknown"

        if confidence is None:
            null_count += count
            target = null_band
        else:
            target = bands[_band_for(float(confidence))]

        target["count"] += count
        target["tiers"][tier] = target["tiers"].get(tier, 0) + count

    return {
        "bands": bands + [null_band],
        "total": total,
        "null_count": null_count,
    }


compute_confidence_band_distribution = confidence_band_distribution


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
    McpServerRegistry.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="confidence-band-0",
                    confidence=0.1,
                    verdict="safe",
                    risk_tier="critical",
                ),
                McpServerRegistry(
                    server_id="confidence-band-1",
                    confidence=0.2,
                    verdict="safe",
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="confidence-band-2",
                    confidence=0.4,
                    verdict="review",
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="confidence-band-3",
                    confidence=0.6,
                    verdict="review",
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="confidence-band-4",
                    confidence=0.8,
                    verdict="unsafe",
                    risk_tier="critical",
                ),
                McpServerRegistry(
                    server_id="confidence-band-5",
                    confidence=None,
                    verdict="unknown",
                    risk_tier="low",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/confidence-bands")
    def confidence_bands(db: Session = Depends(get_session)):
        return confidence_band_distribution(db)

    with TestClient(that_app) as client:
        response = client.get("/api/registry/confidence-bands")
        assert response.status_code == 200
        result = response.json()

    assert result["total"] == 6
    assert sum(band["count"] for band in result["bands"] if band["lo"] is not None) == 5
    null_band = next(band for band in result["bands"] if band["band"] == "null")
    assert null_band["count"] == 1
    assert result["null_count"] == 1
    assert result["bands"][0]["tiers"]["critical"] == 1

    print("PASS")