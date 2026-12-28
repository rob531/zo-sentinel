"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real application score table through the app.db SQLAlchemy session.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def get_axis_version_mix(db: Session) -> List[Dict[str, Any]]:
    """Return row counts and mean p_top for each axis/model-version pair."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.model_version,
            func.count().label("row_count"),
            func.avg(McpLlmAxisScore.p_top).label("avg_p_top"),
        )
        .group_by(McpLlmAxisScore.axis_name, McpLlmAxisScore.model_version)
        .order_by(McpLlmAxisScore.axis_name, McpLlmAxisScore.model_version)
    ).all()

    return [
        {
            "axis_name": axis_name,
            "model_version": model_version,
            "row_count": int(row_count),
            "avg_p_top": float(avg_p_top) if avg_p_top is not None else None,
        }
        for axis_name, model_version, row_count, avg_p_top in rows
    ]


def get_distinct_adapters_per_axis(db: Session) -> List[Dict[str, Any]]:
    """Return the number of distinct adapter hashes for each scored axis."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            func.count(func.distinct(McpLlmAxisScore.adapter_sha256)).label(
                "distinct_adapter_sha256_count"
            ),
        )
        .group_by(McpLlmAxisScore.axis_name)
        .order_by(McpLlmAxisScore.axis_name)
    ).all()

    return [
        {
            "axis_name": axis_name,
            "distinct_adapter_sha256_count": int(distinct_adapter_sha256_count),
        }
        for axis_name, distinct_adapter_sha256_count in rows
    ]


def get_axis_model_version_distribution(
    db: Session,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return the axis/version mix and distinct-adapter counts."""
    return get_axis_version_mix(db), get_distinct_adapters_per_axis(db)


def axis_model_version_distribution(db: Session) -> Dict[str, Any]:
    """Return the complete distribution payload."""
    axis_version_mix, distinct_adapters_per_axis = (
        get_axis_model_version_distribution(db)
    )
    return {
        "axis_version_mix": axis_version_mix,
        "distinct_adapters_per_axis": distinct_adapters_per_axis,
    }


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    seeded = [
        McpLlmAxisScore(
            id=1,
            axis_name="authentication",
            model_version="model-a",
            adapter_sha256="adapter-a",
            server_id="server-a",
            p_top=0.8,
        ),
        McpLlmAxisScore(
            id=2,
            axis_name="authentication",
            model_version="model-b",
            adapter_sha256="adapter-b",
            server_id="server-a",
            p_top=0.6,
        ),
        McpLlmAxisScore(
            id=3,
            axis_name="authorization",
            model_version="model-a",
            adapter_sha256="adapter-a",
            server_id="server-b",
            p_top=0.4,
        ),
        McpLlmAxisScore(
            id=4,
            axis_name="authorization",
            model_version="model-b",
            adapter_sha256="adapter-c",
            server_id="server-b",
            p_top=0.2,
        ),
    ]

    with session_factory() as session:
        session.add_all(seeded)
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/axis/model-version-distribution")
    def axis_model_version_distribution_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return axis_model_version_distribution(db)

    from fastapi.testclient import TestClient

    response = TestClient(that_app).get("/api/axis/model-version-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["axis_version_mix"]) == 4
    assert {entry["row_count"] for entry in payload["axis_version_mix"]} == {1}
    assert len(payload["distinct_adapters_per_axis"]) == 2
    assert {
        entry["axis_name"] for entry in payload["distinct_adapters_per_axis"]
    } == {"authentication", "authorization"}
    print("PASS")