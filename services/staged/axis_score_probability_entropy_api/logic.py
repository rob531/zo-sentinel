"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


BANDS = ("uniform", "mixed", "peaked", "decisive")


def _shannon_entropy(probs: Any) -> Optional[Tuple[float, float]]:
    """Return raw and normalised base-2 entropy for a probability map."""
    if not isinstance(probs, dict) or not probs:
        return None

    values: List[float] = []
    for value in probs.values():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(number) or number < 0:
            continue
        values.append(number)

    if not values:
        return None

    total = sum(values)
    if total <= 0:
        return None

    entropy = -sum(
        (probability / total) * math.log2(probability / total)
        for probability in values
        if probability > 0
    )
    max_entropy = math.log2(len(probs))
    normalised = entropy / max_entropy if max_entropy > 0 else 0.0
    return entropy, max(0.0, min(1.0, normalised))


def _band_for_normalised_entropy(value: float) -> str:
    if value > 0.9:
        return "uniform"
    if value >= 0.6:
        return "mixed"
    if value >= 0.3:
        return "peaked"
    return "decisive"


def compute_probability_entropy(db: Session, axis_name: str) -> Dict[str, Any]:
    """Compute entropy statistics for one axis from the real score table."""
    rows = db.execute(
        select(McpLlmAxisScore).where(McpLlmAxisScore.axis_name == axis_name)
    ).scalars().all()

    total_rows = len(rows)
    band_counts = {band: 0 for band in BANDS}
    entropy_total = 0.0
    normalised_total = 0.0
    computed_rows = 0

    for row in rows:
        result = _shannon_entropy(row.probs)
        if result is None:
            continue

        entropy, normalised = result
        entropy_total += entropy
        normalised_total += normalised
        computed_rows += 1
        band_counts[_band_for_normalised_entropy(normalised)] += 1

    denominator = computed_rows or 1
    bands = [
        {
            "band": band,
            "count": band_counts[band],
            "pct": (band_counts[band] / total_rows * 100.0) if total_rows else 0.0,
        }
        for band in BANDS
    ]

    return {
        "axis_name": axis_name,
        "total_rows": total_rows,
        "avg_entropy": entropy_total / denominator,
        "avg_normalised_entropy": normalised_total / denominator,
        "bands": bands,
    }


# Descriptive aliases retained for thin routers with different naming styles.
probability_entropy = compute_probability_entropy
get_probability_entropy = compute_probability_entropy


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
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as test_db:
        test_db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id=1,
                    axis_name="overall_risk",
                    label="uniform",
                    label_index=0,
                    probs={"safe": 0.5, "unsafe": 0.5},
                    p_top=0.5,
                    p_critical=0.0,
                    p_danger=0.0,
                    model_version="selftest",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id=2,
                    axis_name="overall_risk",
                    label="peaked",
                    label_index=0,
                    probs={"safe": 0.9, "unsafe": 0.1},
                    p_top=0.9,
                    p_critical=0.0,
                    p_danger=0.0,
                    model_version="selftest",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id=3,
                    axis_name="overall_risk",
                    label="mixed",
                    label_index=0,
                    probs={"safe": 0.99, "unsafe": 0.01},
                    p_top=0.99,
                    p_critical=0.0,
                    p_danger=0.0,
                    model_version="selftest",
                ),
            ]
        )
        test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/scores/probability-entropy")
    def probability_entropy_endpoint(
        axis_name: str,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return compute_probability_entropy(db, axis_name)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/scores/probability-entropy",
        params={"axis_name": "overall_risk"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    assert any(
        band["band"] == "decisive" and band["count"] >= 1
        for band in payload["bands"]
    )
    print("PASS")