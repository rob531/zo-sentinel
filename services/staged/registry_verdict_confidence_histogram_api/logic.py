"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


CONFIDENCE_BANDS = [
    "0.0-0.2",
    "0.2-0.4",
    "0.4-0.6",
    "0.6-0.8",
    "0.8-1.0",
]


def verdict_confidence_histogram(db: Session) -> Dict[str, object]:
    """Count registry rows by verdict and confidence band."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.verdict,
            McpServerRegistry.confidence,
        )
    ).all()

    counts_by_verdict: Dict[str, Dict[str, int]] = {}
    totals_by_verdict: Dict[str, int] = {}
    unknown_confidence = 0

    for _server_id, verdict, confidence in rows:
        verdict_key = verdict or "unknown"
        counts_by_verdict.setdefault(
            verdict_key, {band: 0 for band in CONFIDENCE_BANDS}
        )
        totals_by_verdict.setdefault(verdict_key, 0)

        if confidence is None:
            unknown_confidence += 1
        else:
            value = float(confidence)
            if value <= 0.2:
                band = "0.0-0.2"
            elif value <= 0.4:
                band = "0.2-0.4"
            elif value <= 0.6:
                band = "0.4-0.6"
            elif value <= 0.8:
                band = "0.6-0.8"
            elif value <= 1.0:
                band = "0.8-1.0"
            else:
                unknown_confidence += 1
                totals_by_verdict[verdict_key] += 1
                continue

            counts_by_verdict[verdict_key][band] += 1

        totals_by_verdict[verdict_key] += 1

    verdicts = [
        {
            "verdict": verdict,
            "counts": counts_by_verdict[verdict],
            "total": totals_by_verdict[verdict],
        }
        for verdict in sorted(counts_by_verdict)
    ]

    return {
        "bands": CONFIDENCE_BANDS,
        "verdicts": verdicts,
        "unknown_confidence": unknown_confidence,
    }


def registry_verdict_confidence_histogram(db: Session) -> Dict[str, object]:
    """Alias for the registry verdict-confidence histogram computation."""
    return verdict_confidence_histogram(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine)
    McpServerRegistry.__table__.create(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="registry-1",
                    verdict="approved",
                    confidence=0.1,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="registry-2",
                    verdict="approved",
                    confidence=0.35,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="registry-3",
                    verdict="review",
                    confidence=0.5,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="registry-4",
                    verdict="review",
                    confidence=0.9,
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="registry-5",
                    verdict="review",
                    confidence=None,
                    risk_tier="unknown",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/verdict-confidence-histogram")
    def registry_verdict_confidence_histogram_route(
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return verdict_confidence_histogram(db)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/verdict-confidence-histogram")
        assert response.status_code == 200
        payload = response.json()
        assert payload["unknown_confidence"] == 1
        assert sum(item["total"] for item in payload["verdicts"]) == 5

    print("PASS")