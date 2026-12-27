"""logic.py -- p_top distribution computation over real app score rows."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def p_top_distribution(
    db: Session,
    axis_name: Optional[str] = None,
    buckets: int = 10,
) -> Dict[str, object]:
    """Compute a p_top histogram and per-label averages for one or all axes."""
    if buckets <= 0:
        raise ValueError("buckets must be positive")

    statement = select(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.label,
        McpLlmAxisScore.p_top,
    )
    if axis_name is not None:
        statement = statement.where(McpLlmAxisScore.axis_name == axis_name)

    rows = db.execute(statement).all()

    bucket_counts = [0] * buckets
    label_values: Dict[str, List[float]] = {}
    label_counts: Dict[str, int] = {}

    for row_axis_name, row_label, row_p_top in rows:
        label = row_label if row_label is not None else "unknown"
        label_counts[label] = label_counts.get(label, 0) + 1

        if row_p_top is None:
            continue

        value = float(row_p_top)
        label_values.setdefault(label, []).append(value)

        if value <= 0.0:
            bucket_index = 0
        elif value >= 1.0:
            bucket_index = buckets - 1
        else:
            bucket_index = int(value * buckets)
            if bucket_index >= buckets:
                bucket_index = buckets - 1
        bucket_counts[bucket_index] += 1

    histogram = [
        {
            "bucket_index": index,
            "lower": index / buckets,
            "upper": (index + 1) / buckets,
            "count": int(count),
        }
        for index, count in enumerate(bucket_counts)
    ]

    labels = []
    for label in sorted(label_counts):
        values = label_values.get(label, [])
        labels.append(
            {
                "label": label,
                "avg_p_top": (sum(values) / len(values)) if values else None,
                "count": int(label_counts[label]),
            }
        )

    return {
        "axis_name": axis_name if axis_name is not None else "all",
        "buckets": histogram,
        "labels": labels,
        "total": len(rows),
    }


compute_p_top_distribution = p_top_distribution
get_p_top_distribution = p_top_distribution
get_distribution = p_top_distribution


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
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as test_db:
        test_db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-1",
                    axis_name="overall_risk",
                    label="alpha",
                    label_index=0,
                    p_top=0.05,
                    model_version="test-model",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-2",
                    axis_name="overall_risk",
                    label="beta",
                    label_index=1,
                    p_top=0.42,
                    model_version="test-model",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-3",
                    axis_name="overall_risk",
                    label="alpha",
                    label_index=0,
                    p_top=0.95,
                    model_version="test-model",
                ),
            ]
        )
        test_db.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/scores/p-top-distribution")
    def test_route(
        axis_name: Optional[str] = None,
        buckets: int = 10,
        db: Session = Depends(get_session),
    ):
        return p_top_distribution(db, axis_name=axis_name, buckets=buckets)

    response = TestClient(test_app).get(
        "/api/scores/p-top-distribution",
        params={"axis_name": "overall_risk", "buckets": 10},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert sum(bucket["count"] for bucket in payload["buckets"]) == 3
    assert any(
        bucket["lower"] <= 0.42 < bucket["upper"]
        and bucket["count"] == 1
        for bucket in payload["buckets"]
    )
    assert all(
        0 <= bucket["lower"] <= bucket["upper"] <= 1
        for bucket in payload["buckets"]
    )
    print("PASS")