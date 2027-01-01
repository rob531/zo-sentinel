"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def axis_adapter_sha256_mix(db: Session) -> Dict[str, Any]:
    """Return adapter reuse counts for the real LLM axis score table."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.adapter_sha256,
            func.count().label("row_count"),
        )
        .group_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.adapter_sha256,
        )
        .order_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.adapter_sha256,
        )
    ).all()

    by_axis: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    adapter_axes: Dict[str, set[str]] = defaultdict(set)

    for axis_name, adapter_sha256, row_count in rows:
        if adapter_sha256 is None:
            continue
        axis = str(axis_name)
        adapter = str(adapter_sha256)
        by_axis[axis].append(
            {
                "adapter_sha256": adapter,
                "count": int(row_count),
            }
        )
        adapter_axes[adapter].add(axis)

    axes: List[Dict[str, Any]] = []
    for axis_name in sorted(by_axis):
        adapters = by_axis[axis_name]
        axes.append(
            {
                "axis_name": axis_name,
                "distinct_adapters": len(adapters),
                "adapters": adapters,
            }
        )

    shared_adapters = [
        {
            "adapter_sha256": adapter,
            "axis_count": len(axis_names),
        }
        for adapter, axis_names in sorted(adapter_axes.items())
        if len(axis_names) > 1
    ]

    return {
        "global_distinct_adapters": len(adapter_axes),
        "axes": axes,
        "shared_adapters": shared_adapters,
    }


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)

    with Session(engine) as db:
        db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="axis-a",
                    adapter_sha256="a" * 64,
                    model_version="v1",
                    server_id=101,
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="axis-a",
                    adapter_sha256="a" * 64,
                    model_version="v1",
                    server_id=102,
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="axis-b",
                    adapter_sha256="a" * 64,
                    model_version="v1",
                    server_id=103,
                ),
                McpLlmAxisScore(
                    id=4,
                    axis_name="axis-c",
                    adapter_sha256="b" * 64,
                    model_version="v1",
                    server_id=104,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with Session(engine) as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/axis/adapter-sha256-mix")
    def adapter_sha256_mix(db: Session = Depends(get_session)):
        return axis_adapter_sha256_mix(db)

    response = TestClient(test_app).get("/api/axis/adapter-sha256-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["global_distinct_adapters"] == 2
    assert any(
        item["adapter_sha256"] == "a" * 64 and item["axis_count"] == 2
        for item in payload["shared_adapters"]
    )
    assert all(axis["distinct_adapters"] == 1 for axis in payload["axes"])
    print("PASS")