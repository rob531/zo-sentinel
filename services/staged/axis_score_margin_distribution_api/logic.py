"""logic.py -- axis score margin distribution computation layer."""
from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


BANDS = (
    "0.00-0.05",
    "0.05-0.15",
    "0.15-0.30",
    "0.30-0.50",
    "0.50-1.00",
)
UNRANKABLE = "unrankable"


def _probability_values(probs: Any) -> List[float]:
    """Extract numeric probabilities from the model's JSON probability blob."""
    value = probs
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []

    if isinstance(value, dict):
        values: Iterable[Any] = value.values()
    elif isinstance(value, list):
        values = []
        for item in value:
            if isinstance(item, dict):
                for key in ("prob", "probability", "p", "value"):
                    if key in item:
                        values = list(values) + [item[key]]
                        break
            else:
                values = list(values) + [item]
    else:
        return []

    result: List[float] = []
    for item in values:
        try:
            result.append(float(item))
        except (TypeError, ValueError):
            continue
    return result


def _band_for_margin(margin: float) -> str:
    if margin < 0.05:
        return BANDS[0]
    if margin < 0.15:
        return BANDS[1]
    if margin < 0.30:
        return BANDS[2]
    if margin < 0.50:
        return BANDS[3]
    return BANDS[4]


def axis_score_margin_distribution(
    db: Session,
    axis_name: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Return the margin distribution for the SFT model's axis scores."""
    statement = select(McpLlmAxisScore)
    if axis_name:
        statement = statement.where(McpLlmAxisScore.axis_name == axis_name)
    statement = statement.order_by(McpLlmAxisScore.id)

    rows = list(db.execute(statement).scalars())
    counts = {band: 0 for band in BANDS}
    counts[UNRANKABLE] = 0
    margins: List[float] = []
    sample_rows = rows[: max(0, int(limit))]

    for row in rows:
        probabilities = sorted(_probability_values(row.probs), reverse=True)
        if len(probabilities) < 2:
            counts[UNRANKABLE] += 1
            continue
        margin = probabilities[0] - probabilities[1]
        margins.append(margin)
        counts[_band_for_margin(margin)] += 1

    sample = []
    for row in sample_rows:
        probabilities = sorted(_probability_values(row.probs), reverse=True)
        margin = (
            probabilities[0] - probabilities[1]
            if len(probabilities) >= 2
            else None
        )
        p_top = row.p_top if row.p_top is not None else (
            probabilities[0] if probabilities else None
        )
        sample.append(
            {
                "server_id": row.server_id,
                "label": row.label,
                "p_top": p_top,
                "p_critical": row.p_critical,
                "p_danger": row.p_danger,
                "margin": margin,
            }
        )

    return {
        "axis_name": axis_name or None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_rows": len(rows),
        "bands": [
            {"band": band, "count": counts[band]}
            for band in (*BANDS, UNRANKABLE)
        ],
        "mean_margin": statistics.fmean(margins) if margins else None,
        "median_margin": statistics.median(margins) if margins else None,
        "sample": sample,
    }


# Kept as a small compatibility surface for thin routers that use either name.
margin_distribution = axis_score_margin_distribution
get_margin_distribution = axis_score_margin_distribution


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)

    with Session(engine) as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="demo",
                    model_version="test",
                    server_id="server-1",
                    label="alpha",
                    probs=json.dumps({"alpha": 0.70, "beta": 0.20, "gamma": 0.10}),
                    p_top=0.70,
                    p_critical=0.10,
                    p_danger=0.20,
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="demo",
                    model_version="test",
                    server_id="server-2",
                    label="alpha",
                    probs=json.dumps({"alpha": 0.95}),
                    p_top=0.95,
                    p_critical=0.05,
                    p_danger=0.05,
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="demo",
                    model_version="test",
                    server_id="server-3",
                    label="alpha",
                    probs=json.dumps({"alpha": 0.80, "beta": 0.20}),
                    p_top=0.80,
                    p_critical=0.20,
                    p_danger=0.20,
                ),
                McpLlmAxisScore(
                    id=4,
                    axis_name="demo",
                    model_version="test",
                    server_id="server-4",
                    label="alpha",
                    probs=json.dumps({"alpha": 0.55, "beta": 0.45}),
                    p_top=0.55,
                    p_critical=0.45,
                    p_danger=0.45,
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()

    @local_app.get("/api/axis-scores/margin-distribution")
    def margin_distribution_endpoint(
        axis_name: str = "",
        limit: int = 100,
        db: Session = Depends(get_session),
    ):
        return axis_score_margin_distribution(db, axis_name=axis_name, limit=limit)

    def override_get_session():
        with Session(engine) as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get(
            "/api/axis-scores/margin-distribution",
            params={"axis_name": "demo", "limit": 10},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 4
        assert sum(item["count"] for item in payload["bands"]) == 4
        unrankable = next(
            item for item in payload["bands"] if item["band"] == "unrankable"
        )
        assert unrankable["count"] == 1
        expected_mean = (0.50 + 0.60 + 0.10) / 3
        assert abs(payload["mean_margin"] - expected_mean) < 0.001

    print("PASS")