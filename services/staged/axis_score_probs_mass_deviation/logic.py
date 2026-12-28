"""logic.py -- probability-mass deviation computation for axis scores."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


_BUCKET_NAMES = (
    "mass_ok",
    "mass_drift_low",
    "mass_drift_high",
    "mass_unparsable",
)


def _parse_probability_object(raw: Any) -> Optional[Dict[str, float]]:
    """Return a JSON object containing only finite numeric values."""
    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None

    if not isinstance(value, dict):
        return None

    parsed: Dict[str, float] = {}
    for key, item in value.items():
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return None
        number = float(item)
        if not math.isfinite(number):
            return None
        parsed[str(key)] = number
    return parsed


def axis_score_probs_mass_deviation(db: Session) -> Dict[str, Any]:
    """Compute probability-mass deviations for all recorded axis scores."""
    rows = db.execute(select(McpLlmAxisScore)).scalars().all()
    buckets = {name: 0 for name in _BUCKET_NAMES}
    offenders: list[Dict[str, Any]] = []

    for row in rows:
        probs = _parse_probability_object(row.probs)
        if probs is None:
            buckets["mass_unparsable"] += 1
            continue

        mass_sum = float(sum(probs.values()))
        deviation = abs(mass_sum - 1.0)

        if deviation <= 0.02:
            bucket = "mass_ok"
        elif deviation <= 0.10:
            bucket = "mass_drift_low"
        else:
            bucket = "mass_drift_high"
        buckets[bucket] += 1

        offenders.append(
            {
                "server_id": row.server_id,
                "axis_name": row.axis_name,
                "mass_sum": mass_sum,
                "deviation": deviation,
                "scored_at": row.scored_at,
            }
        )

    offenders.sort(key=lambda item: item["deviation"], reverse=True)
    return {
        "total_rows": len(rows),
        "buckets": buckets,
        "worst_offenders": offenders[:20],
    }


def get_axis_score_probs_mass_deviation(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the resource-style name."""
    return axis_score_probs_mass_deviation(db)


def compute_axis_score_probs_mass_deviation(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the compute-style name."""
    return axis_score_probs_mass_deviation(db)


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
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-exact",
                    axis_name="safety",
                    model_version="test-model",
                    probs={"a": 0.5, "b": 0.5},
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-low",
                    axis_name="safety",
                    model_version="test-model",
                    probs={"a": 0.45, "b": 0.45},
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-high",
                    axis_name="safety",
                    model_version="test-model",
                    probs={"a": 0.8, "b": 0.8},
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id="server-unparsable",
                    axis_name="safety",
                    model_version="test-model",
                    probs=None,
                ),
                McpLlmAxisScore(
                    id=5,
                    server_id="server-invalid",
                    axis_name="safety",
                    model_version="test-model",
                    probs={"a": "not-a-number"},
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/self-test")
    def self_test(db: Session = Depends(get_session)):
        return axis_score_probs_mass_deviation(db)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/self-test")
    payload = response.json()

    assert response.status_code == 200
    assert payload["total_rows"] == 5
    assert payload["buckets"]["mass_ok"] > 0
    assert payload["buckets"]["mass_drift_high"] > 0
    assert isinstance(payload["worst_offenders"], list)
    print("PASS")