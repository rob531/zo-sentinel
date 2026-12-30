"""logic.py -- confidence and risk-tier cross-analysis for the server registry."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Tuple

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


HIGH_RISK_TIERS = frozenset({"critical", "high"})

CONFIDENCE_BAND_ORDER = {
    "lt_0.3": 0,
    "0.3_0.5": 1,
    "0.5_0.7": 2,
    "gte_0.7": 3,
    "unknown": 4,
}


class ConfidenceTierBucket(BaseModel):
    tier: str
    confidence_band: str
    count: int
    avg_confidence: float


class ConfidenceTierCrossResponse(BaseModel):
    buckets: List[ConfidenceTierBucket]
    total: int
    low_confidence_high_risk: int


def confidence_band(confidence: float | None) -> str:
    """Map a confidence value to its reporting band."""
    if confidence is None:
        return "unknown"
    if confidence < 0.3:
        return "lt_0.3"
    if confidence < 0.5:
        return "0.3_0.5"
    if confidence < 0.7:
        return "0.5_0.7"
    return "gte_0.7"


def _normalized_tier(tier: str | None) -> str:
    return (tier or "unknown").strip().lower()


def confidence_tier_cross(db: Session) -> Dict[str, object]:
    """Compute confidence bands grouped by registry risk tier."""
    rows = db.execute(
        select(McpServerRegistry.risk_tier, McpServerRegistry.confidence)
    ).all()

    grouped: Dict[Tuple[str, str], List[float]] = defaultdict(list)
    total = 0
    low_confidence_high_risk = 0

    for tier, confidence in rows:
        tier_value = tier or "unknown"
        tier_key = _normalized_tier(tier)
        band = confidence_band(confidence)
        grouped[(tier_value, band)].append(
            float(confidence) if confidence is not None else 0.0
        )
        total += 1
        if tier_key in HIGH_RISK_TIERS and confidence is not None and confidence < 0.5:
            low_confidence_high_risk += 1

    buckets = []
    for (tier, band), values in grouped.items():
        non_null_values = values if band != "unknown" else []
        average = (
            sum(non_null_values) / len(non_null_values)
            if non_null_values
            else 0.0
        )
        buckets.append(
            ConfidenceTierBucket(
                tier=tier,
                confidence_band=band,
                count=len(values),
                avg_confidence=float(average),
            )
        )

    buckets.sort(
        key=lambda bucket: (
            bucket.tier.lower(),
            CONFIDENCE_BAND_ORDER.get(bucket.confidence_band, 99),
        )
    )

    return {
        "buckets": buckets,
        "total": total,
        "low_confidence_high_risk": low_confidence_high_risk,
    }


app = FastAPI()


@app.get(
    "/api/registry/confidence-tier-cross",
    response_model=ConfidenceTierCrossResponse,
)
def get_confidence_tier_cross(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return confidence_tier_cross(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="seed-critical-low",
                    risk_tier="critical",
                    confidence=0.2,
                    verdict="malicious",
                    last_assessed=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="seed-critical-medium",
                    risk_tier="critical",
                    confidence=0.4,
                    verdict="suspicious",
                    last_assessed=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="seed-high-low",
                    risk_tier="high",
                    confidence=0.2,
                    verdict="malicious",
                    last_assessed=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="seed-high-high",
                    risk_tier="high",
                    confidence=0.8,
                    verdict="trusted",
                    last_assessed=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.add_api_route(
        "/api/registry/confidence-tier-cross",
        get_confidence_tier_cross,
        methods=["GET"],
        response_model=ConfidenceTierCrossResponse,
    )

    with TestClient(that_app) as client:
        response = client.get("/api/registry/confidence-tier-cross")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["low_confidence_high_risk"] == 3
        assert any(
            bucket["tier"] == "critical"
            and bucket["confidence_band"] == "lt_0.3"
            and bucket["count"] == 1
            for bucket in payload["buckets"]
        )

    print("PASS")