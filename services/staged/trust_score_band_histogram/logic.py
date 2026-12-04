"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real application registry through app.db and computes trust-score
bands and verdict counts without writing to the database.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = (
    ("0-20", 0, 20),
    ("20-40", 20, 40),
    ("40-60", 40, 60),
    ("60-80", 60, 80),
    ("80-100", 80, 100),
)


def get_trust_score_bands(db: Session) -> Dict[str, object]:
    """Return trust-score band counts and per-band verdict counts."""
    rows = db.execute(
        select(McpServerRegistry.trust_score, McpServerRegistry.verdict)
    ).all()

    band_counts: Dict[str, int] = {band: 0 for band, _, _ in _BANDS}
    band_verdicts: Dict[str, Dict[str, int]] = {
        band: {} for band, _, _ in _BANDS
    }
    scored = 0
    unknown = 0

    for trust_score, verdict in rows:
        if trust_score is None:
            unknown += 1
            continue

        scored += 1
        band = _band_for_score(float(trust_score))
        band_counts[band] += 1
        verdict_name = verdict if verdict is not None else "unknown"
        band_verdicts[band][verdict_name] = (
            band_verdicts[band].get(verdict_name, 0) + 1
        )

    bands: List[Dict[str, object]] = []
    for band, minimum, maximum in _BANDS:
        bands.append(
            {
                "band": band,
                "min": minimum,
                "max": maximum,
                "count": band_counts[band],
                "verdicts": band_verdicts[band],
            }
        )

    bands.append(
        {
            "band": "unknown",
            "min": None,
            "max": None,
            "count": unknown,
            "verdicts": {},
        }
    )

    return {
        "total": scored + unknown,
        "scored": scored,
        "unknown": unknown,
        "bands": bands,
    }


def _band_for_score(score: float) -> str:
    """Map a score to one of the configured trust-score bands."""
    if score < 20:
        return "0-20"
    if score < 40:
        return "20-40"
    if score < 60:
        return "40-60"
    if score < 80:
        return "60-80"
    return "80-100"


# Compatibility aliases for routers and callers using the service name.
trust_score_band_histogram = get_trust_score_bands
get_trust_score_band_histogram = get_trust_score_bands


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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-10",
                    trust_score=10,
                    verdict="verdict-a",
                ),
                McpServerRegistry(
                    server_id="self-test-35",
                    trust_score=35,
                    verdict="verdict-b",
                ),
                McpServerRegistry(
                    server_id="self-test-50",
                    trust_score=50,
                    verdict="verdict-c",
                ),
                McpServerRegistry(
                    server_id="self-test-90",
                    trust_score=90,
                    verdict="verdict-d",
                ),
                McpServerRegistry(
                    server_id="self-test-null",
                    trust_score=None,
                    verdict="verdict-e",
                ),
            ]
        )
        session.commit()

        self_test_app = FastAPI()
        self_test_app.dependency_overrides[get_session] = lambda: session

        @self_test_app.get("/api/registry/trust-score-bands")
        def trust_score_bands() -> Dict[str, object]:
            return get_trust_score_bands(session)

        with TestClient(self_test_app) as client:
            response = client.get("/api/registry/trust-score-bands")
            assert response.status_code == 200
            payload = response.json()
            assert payload["scored"] == 4
            assert payload["unknown"] == 1
            assert sum(band["count"] for band in payload["bands"]) == 5
            assert next(
                band["count"]
                for band in payload["bands"]
                if band["band"] == "80-100"
            ) == 1

    print("PASS")