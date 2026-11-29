"""Logic for the verdict confidence distribution service."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


CONFIDENCE_BANDS = (
    "[0,0.25)",
    "[0.25,0.5)",
    "[0.5,0.75)",
    "[0.75,1.0]",
)
MISSING_BAND = "missing"


def _confidence_band(confidence: Any) -> str:
    if confidence is None:
        return MISSING_BAND
    if confidence < 0.25:
        return CONFIDENCE_BANDS[0]
    if confidence < 0.5:
        return CONFIDENCE_BANDS[1]
    if confidence < 0.75:
        return CONFIDENCE_BANDS[2]
    return CONFIDENCE_BANDS[3]


def get_confidence_distribution(db: Session) -> Dict[str, Any]:
    """Return confidence-band and band-by-verdict counts for registered servers."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.confidence,
            McpServerRegistry.verdict,
        )
    ).all()

    counts = {band: 0 for band in (*CONFIDENCE_BANDS, MISSING_BAND)}
    verdict_counts: Dict[str, Dict[str, int]] = {
        band: {} for band in (*CONFIDENCE_BANDS, MISSING_BAND)
    }

    for _server_id, confidence, verdict in rows:
        band = _confidence_band(confidence)
        counts[band] += 1
        if verdict is not None:
            verdict_counts[band][verdict] = (
                verdict_counts[band].get(verdict, 0) + 1
            )

    bands = [
        {
            "band": band,
            "count": counts[band],
            "verdicts": verdict_counts[band],
        }
        for band in (*CONFIDENCE_BANDS, MISSING_BAND)
    ]

    return {
        "total": len(rows),
        "bands": bands,
        "missing_confidence": counts[MISSING_BAND],
    }


confidence_distribution = get_confidence_distribution
build_confidence_distribution = get_confidence_distribution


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
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="one",
                    confidence=0.10,
                    verdict="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="two",
                    confidence=0.30,
                    verdict="HIGH_RISK_ISOLATED",
                ),
                McpServerRegistry(
                    server_id="three",
                    confidence=0.60,
                    verdict="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="four",
                    confidence=0.90,
                    verdict="HIGH_RISK_ISOLATED",
                ),
                McpServerRegistry(
                    server_id="five",
                    confidence=None,
                    verdict="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="six",
                    confidence=None,
                    verdict="HIGH_RISK_ISOLATED",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/verdict/confidence")
    def confidence_distribution_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_confidence_distribution(db)

    response = TestClient(test_app).get("/api/verdict/confidence")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 6
    assert sum(band["count"] for band in payload["bands"]) == payload["total"]
    assert payload["missing_confidence"] == 2
    missing = next(
        band for band in payload["bands"] if band["band"] == MISSING_BAND
    )
    assert missing["count"] == 2
    assert sum(
        sum(band["verdicts"].values()) for band in payload["bands"]
    ) == 6
    print("PASS")