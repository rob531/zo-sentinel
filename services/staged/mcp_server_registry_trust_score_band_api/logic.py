"""logic.py -- trust-score band computation over the real app registry."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = (
    ("[0,20)", 0.0, 20.0),
    ("[20,40)", 20.0, 40.0),
    ("[40,60)", 40.0, 60.0),
    ("[60,80)", 60.0, 80.0),
    ("[80,100]", 80.0, 100.0),
)


def _band_for_score(score: float) -> str:
    for band, minimum, maximum in _BANDS:
        if minimum <= score < maximum:
            return band
    if score == 100.0:
        return "[80,100]"
    return "[80,100]"


def get_trust_score_bands(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, object]:
    """Return registry counts and distinct risk tiers grouped by trust band."""
    statement = select(
        McpServerRegistry.trust_score,
        McpServerRegistry.risk_tier,
    )
    if registry_source is not None:
        statement = statement.where(
            McpServerRegistry.registry_source == registry_source
        )

    rows = db.execute(statement).all()

    counts = {band: 0 for band, _, _ in _BANDS}
    counts["unscored"] = 0
    tiers: Dict[str, set[str]] = {band: set() for band, _, _ in _BANDS}
    tiers["unscored"] = set()

    for score, risk_tier in rows:
        if score is None:
            band = "unscored"
        else:
            band = _band_for_score(float(score))

        counts[band] += 1
        if risk_tier is not None:
            tiers[band].add(str(risk_tier))

    bands: List[Dict[str, object]] = []
    for band, minimum, maximum in _BANDS:
        bands.append(
            {
                "band": band,
                "min_score": minimum,
                "max_score": maximum,
                "count": counts[band],
                "tiers": sorted(tiers[band]),
            }
        )
    bands.append(
        {
            "band": "unscored",
            "min_score": 0.0,
            "max_score": 0.0,
            "count": counts["unscored"],
            "tiers": sorted(tiers["unscored"]),
        }
    )

    total_servers = len(rows)
    scored_servers = sum(counts[band] for band, _, _ in _BANDS)
    scored_fraction = (
        float(scored_servers) / float(total_servers) if total_servers else 0.0
    )

    return {
        "registry_source": registry_source,
        "total_servers": total_servers,
        "bands": bands,
        "scored_fraction": scored_fraction,
    }


def compute_trust_score_bands(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, object]:
    """Alias for callers that use the computation-oriented function name."""
    return get_trust_score_bands(db, registry_source)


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    session.add_all(
        [
            McpServerRegistry(
                server_id="one",
                name="one",
                registry_source="alpha",
                trust_score=10.0,
                verdict="ok",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="two",
                name="two",
                registry_source="alpha",
                trust_score=55.0,
                verdict="review",
                risk_tier="medium",
            ),
            McpServerRegistry(
                server_id="three",
                name="three",
                registry_source="alpha",
                trust_score=95.0,
                verdict="ok",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="four",
                name="four",
                registry_source="alpha",
                trust_score=None,
                verdict="unknown",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="five",
                name="five",
                registry_source="beta",
                trust_score=25.0,
                verdict="ok",
                risk_tier="medium",
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/trust-score-bands")
    def trust_score_bands(registry_source: str | None = None) -> Dict[str, object]:
        return get_trust_score_bands(session, registry_source)

    test_app.dependency_overrides[get_session] = lambda: session
    client = TestClient(test_app)

    response = client.get("/api/registry/trust-score-bands")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 5
    assert next(
        band for band in payload["bands"] if band["band"] == "unscored"
    )["count"] == 1
    assert next(
        band for band in payload["bands"] if band["band"] == "[40,60)"
    )["count"] == 1

    response = client.get(
        "/api/registry/trust-score-bands", params={"registry_source": "alpha"}
    )
    assert response.status_code == 200
    assert response.json()["total_servers"] == 4

    print("PASS")