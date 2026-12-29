"""logic.py -- confidence/verdict matrix computation over the real registry."""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = ("none", "low", "mid", "high")


def _confidence_band(confidence: Optional[float]) -> str:
    if confidence is None:
        return "none"
    value = float(confidence)
    if value < 0.5:
        return "low"
    if value < 0.8:
        return "mid"
    return "high"


def compute_confidence_verdict_matrix(db: Session) -> Dict[str, object]:
    """Build a verdict-by-confidence-band matrix from the registry."""
    rows = db.execute(
        select(McpServerRegistry.verdict, McpServerRegistry.confidence)
    ).all()

    verdict_totals: Dict[str, int] = {}
    band_counts: Dict[str, Dict[str, int]] = {}
    missing_confidence = 0
    confidence_values: List[float] = []

    for verdict, confidence in rows:
        verdict_name = verdict or "unknown"
        band = _confidence_band(confidence)

        verdict_totals[verdict_name] = verdict_totals.get(verdict_name, 0) + 1
        if verdict_name not in band_counts:
            band_counts[verdict_name] = {band_name: 0 for band_name in _BANDS}
        band_counts[verdict_name][band] += 1

        if confidence is None:
            missing_confidence += 1
        else:
            confidence_values.append(float(confidence))

    matrix: List[Dict[str, object]] = []
    for verdict_name in sorted(band_counts):
        for band in sorted(_BANDS):
            matrix.append(
                {
                    "verdict": verdict_name,
                    "band": band,
                    "count": band_counts[verdict_name][band],
                }
            )

    verdict_counts = [
        {"verdict": verdict_name, "count": verdict_totals[verdict_name]}
        for verdict_name in sorted(verdict_totals)
    ]

    mean_confidence = (
        sum(confidence_values) / len(confidence_values) if confidence_values else None
    )

    return {
        "matrix": matrix,
        "verdict_counts": verdict_counts,
        "summary": {
            "total_servers": len(rows),
            "verdicts_missing_confidence": missing_confidence,
            "mean_confidence": mean_confidence,
            "verdict_counts": dict(sorted(verdict_totals.items())),
        },
    }


def get_confidence_verdict_matrix(db: Session) -> Dict[str, object]:
    """Compatibility entry point for the API router."""
    return compute_confidence_verdict_matrix(db)


def build_confidence_verdict_matrix(db: Session) -> Dict[str, object]:
    """Compatibility entry point for callers using the build naming convention."""
    return compute_confidence_verdict_matrix(db)


def get_registry_confidence_verdict_matrix(db: Session) -> Dict[str, object]:
    """Compatibility entry point for the registry API."""
    return compute_confidence_verdict_matrix(db)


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
    McpServerRegistry.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()

    seeded = [
        ("server-1", "trusted", None),
        ("server-2", "trusted", 0.2),
        ("server-3", "review", 0.6),
        ("server-4", "review", 0.9),
        ("server-5", "blocked", 0.2),
        ("server-6", "blocked", 0.9),
    ]
    for server_id, verdict, confidence in seeded:
        testing_session.add(
            McpServerRegistry(
                server_id=server_id,
                verdict=verdict,
                confidence=confidence,
            )
        )
    testing_session.commit()

    def override_get_session():
        session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()

    @that_app.get("/api/registry/confidence-verdict-matrix")
    def confidence_verdict_matrix(session=__import__("fastapi").Depends(get_session)):
        return compute_confidence_verdict_matrix(session)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/registry/confidence-verdict-matrix"
    )
    assert response.status_code == 200
    payload = response.json()
    assert sum(cell["count"] for cell in payload["matrix"]) == len(seeded)
    assert payload["summary"]["verdicts_missing_confidence"] == 1
    assert payload["summary"]["total_servers"] == len(seeded)
    print("PASS")