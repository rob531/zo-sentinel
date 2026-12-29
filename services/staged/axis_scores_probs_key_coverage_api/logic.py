"""Data and computation layer for axis score probability key coverage."""

from __future__ import annotations

from collections import Counter
from typing import Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


def axis_scores_probs_key_coverage(db: Session) -> Dict[str, object]:
    """Return probability-key coverage grouped by axis."""
    rows = db.execute(
        select(McpLlmAxisScore.axis_name, McpLlmAxisScore.probs)
        .select_from(McpLlmAxisScore)
        .outerjoin(
            McpServerRegistry,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
    ).all()

    grouped: Dict[str, Dict[str, object]] = {}
    total_rows = 0

    for axis_name, probs in rows:
        axis = str(axis_name) if axis_name is not None else "unknown"
        if axis not in grouped:
            grouped[axis] = {
                "rows": 0,
                "rows_with_probs": 0,
                "rows_empty": 0,
                "keys": Counter(),
            }

        entry = grouped[axis]
        entry["rows"] = int(entry["rows"]) + 1
        total_rows += 1

        if isinstance(probs, dict) and probs:
            entry["rows_with_probs"] = int(entry["rows_with_probs"]) + 1
            for key in probs.keys():
                entry["keys"][str(key)] += 1
        else:
            entry["rows_empty"] = int(entry["rows_empty"]) + 1

    axes: List[Dict[str, object]] = []
    for axis_name in sorted(grouped):
        entry = grouped[axis_name]
        key_counts = entry["keys"]
        axes.append(
            {
                "axis_name": axis_name,
                "rows": entry["rows"],
                "rows_with_probs": entry["rows_with_probs"],
                "rows_empty": entry["rows_empty"],
                "keys": [
                    {"key": key, "count": int(key_counts[key])}
                    for key in sorted(key_counts)
                ],
            }
        )

    return {"axes": axes, "total_rows": total_rows}


def get_axis_scores_probs_key_coverage(db: Session) -> Dict[str, object]:
    """Return probability-key coverage grouped by axis."""
    return axis_scores_probs_key_coverage(db)


def compute_axis_scores_probs_key_coverage(db: Session) -> Dict[str, object]:
    """Return probability-key coverage grouped by axis."""
    return axis_scores_probs_key_coverage(db)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker_factory(engine)

    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="fixture-server-a",
                    name="Fixture Server A",
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="fixture-server-b",
                    name="Fixture Server B",
                    risk_tier="low",
                ),
                McpLlmAxisScore(
                    id=1,
                    server_id="fixture-server-a",
                    axis_name="axis_a",
                    model_version="fixture-model",
                    probs={"a": 0.6, "b": 0.4},
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="fixture-server-a",
                    axis_name="axis_b",
                    model_version="fixture-model",
                    probs={},
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="fixture-server-b",
                    axis_name="axis_c",
                    model_version="fixture-model",
                    probs=None,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/axis/scores/probs-key-coverage")
    def coverage(db: Session = Depends(get_session)):
        return axis_scores_probs_key_coverage(db)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/axis/scores/probs-key-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["axes"]) == 3
        assert payload["total_rows"] == 3

        axes = {axis["axis_name"]: axis for axis in payload["axes"]}
        assert axes["axis_a"]["rows"] == 1
        assert axes["axis_a"]["rows_with_probs"] == 1
        assert axes["axis_a"]["rows_empty"] == 0
        assert axes["axis_a"]["keys"] == [
            {"key": "a", "count": 1},
            {"key": "b", "count": 1},
        ]
        assert axes["axis_b"]["rows_empty"] == 1
        assert axes["axis_c"]["rows_empty"] == 1

    print("PASS")


def sessionmaker_factory(engine):
    from sqlalchemy.orm import sessionmaker

    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


if __name__ == "__main__":
    _self_test()