"""Data and computation layer for axis probability entropy statistics."""
from __future__ import annotations

import json
import math
from typing import Any, Dict, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


BANDS = ("near_zero", "low", "medium", "high", "maximal")


def calculate_entropy(probs: Mapping[str, float]) -> float:
    """Return Shannon entropy in bits for a label-to-probability mapping."""
    terms = []
    for probability in probs.values():
        if probability > 0.0:
            terms.append(-probability * math.log2(probability))
    return math.fsum(terms)


def classify_entropy_band(entropy: float) -> str:
    """Map entropy to its configured band."""
    if entropy <= 0.5:
        return "near_zero"
    if entropy <= 1.0:
        return "low"
    if entropy <= 2.0:
        return "medium"
    if entropy <= 3.0:
        return "high"
    return "maximal"


def _decode_probs(raw: Any) -> Optional[Dict[str, float]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return None

    if not isinstance(raw, dict):
        return None

    probabilities: Dict[str, float] = {}
    for label, value in raw.items():
        if isinstance(value, bool):
            continue
        try:
            probability = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(probability) and 0.0 <= probability <= 1.0:
            probabilities[str(label)] = probability
    return probabilities


def compute_axis_probs_entropy(db: Session) -> Dict[str, Any]:
    """Compute per-axis entropy bands and means from real axis-score rows."""
    rows = db.execute(
        select(McpLlmAxisScore.axis_name, McpLlmAxisScore.probs).order_by(
            McpLlmAxisScore.id
        )
    ).all()

    axes: Dict[str, Dict[str, Any]] = {}
    total_rows = 0

    for axis_name, raw_probs in rows:
        probabilities = _decode_probs(raw_probs)
        if probabilities is None or not probabilities:
            continue

        entropy = calculate_entropy(probabilities)
        axis_key = axis_name or "unknown"
        axis = axes.setdefault(
            axis_key,
            {
                "total": 0,
                "bands": {band: 0 for band in BANDS},
                "mean_entropy": 0.0,
            },
        )

        axis["total"] += 1
        axis["bands"][classify_entropy_band(entropy)] += 1
        axis["mean_entropy"] = (
            axis["mean_entropy"] * (axis["total"] - 1) + entropy
        ) / axis["total"]
        total_rows += 1

    return {"axes": axes, "total_rows": total_rows}


def get_axis_probs_entropy(db: Session) -> Dict[str, Any]:
    return compute_axis_probs_entropy(db)


def axis_probs_entropy(db: Session) -> Dict[str, Any]:
    return compute_axis_probs_entropy(db)


def probs_entropy_by_axis(db: Session) -> Dict[str, Any]:
    return compute_axis_probs_entropy(db)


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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    seeded = [
        McpLlmAxisScore(
            id=1,
            server_id=101,
            axis_name="security",
            model_version="test-model",
            probs=json.dumps({"safe": 1.0}),
        ),
        McpLlmAxisScore(
            id=2,
            server_id=102,
            axis_name="quality",
            model_version="test-model",
            probs=json.dumps(
                {"excellent": 0.25, "good": 0.25, "fair": 0.25, "poor": 0.25}
            ),
        ),
        McpLlmAxisScore(
            id=3,
            server_id=103,
            axis_name="quality",
            model_version="test-model",
            probs=json.dumps({"safe": 1.0}),
        ),
    ]

    with SessionLocal() as session:
        session.add_all(seeded)
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app = FastAPI()

    @local_app.get("/api/axis/probs-entropy")
    def axis_probs_entropy_route(db: Session = Depends(get_session)):
        return compute_axis_probs_entropy(db)

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/axis/probs-entropy")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 3
        assert payload["axes"]["security"]["bands"]["near_zero"] == 1
        assert payload["axes"]["quality"]["bands"]["medium"] == 1
        assert payload["axes"]["quality"]["bands"]["near_zero"] == 1

    print("PASS")