"""logic.py -- axis adapter SHA variant counts from the real score data."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def axis_adapter_sha_variant_count(
    db: Session,
    axis_name: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, object]:
    """Return adapter SHA variant and server counts grouped by axis."""
    if limit is not None and limit <= 0:
        return {"axes": [], "total_axes": 0}

    adapter_counts = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            func.count(func.distinct(McpLlmAxisScore.adapter_sha256)),
        )
        .where(McpLlmAxisScore.adapter_sha256.is_not(None))
        .where(
            McpLlmAxisScore.axis_name == axis_name
            if axis_name is not None
            else McpLlmAxisScore.axis_name.is_not(None)
        )
        .group_by(McpLlmAxisScore.axis_name)
        .order_by(McpLlmAxisScore.axis_name)
    ).all()

    selected_axes = [str(row[0]) for row in adapter_counts[:limit]]
    counts_by_axis = {str(row[0]): int(row[1]) for row in adapter_counts[:limit]}
    if not selected_axes:
        return {"axes": [], "total_axes": 0}

    server_rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.adapter_sha256,
            func.count(func.distinct(McpLlmAxisScore.server_id)),
        )
        .where(McpLlmAxisScore.adapter_sha256.is_not(None))
        .where(McpLlmAxisScore.axis_name.in_(selected_axes))
        .group_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.adapter_sha256,
        )
        .order_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.adapter_sha256,
        )
    ).all()

    servers_by_axis: Dict[str, List[Dict[str, object]]] = {
        axis: [] for axis in selected_axes
    }
    for row_axis, adapter_sha256, server_count in server_rows:
        full_sha = str(adapter_sha256)
        servers_by_axis[str(row_axis)].append(
            {
                "adapter_sha256": full_sha[:12],
                "adapter_sha256_full": full_sha,
                "server_count": int(server_count),
            }
        )

    axes = [
        {
            "axis_name": axis,
            "adapter_count": counts_by_axis.get(axis, 0),
            "servers": servers_by_axis.get(axis, []),
        }
        for axis in selected_axes
    ]
    return {"axes": axes, "total_axes": len(axes)}


# Compatibility names for thin routers using the service's singular or plural form.
axis_adapter_sha_variant_counts = axis_adapter_sha_variant_count
get_axis_adapter_sha_variant_counts = axis_adapter_sha_variant_count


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
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="overall_risk",
                    model_version="test-model",
                    server_id="server-a",
                    adapter_sha256="aaa",
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="overall_risk",
                    model_version="test-model",
                    server_id="server-b",
                    adapter_sha256="aaa",
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="overall_risk",
                    model_version="test-model",
                    server_id="server-c",
                    adapter_sha256="bbb",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/axis/adapter-sha-variants")
    def adapter_sha_variants(
        axis: str,
        limit: int = 100,
        db: Session = Depends(get_session),
    ):
        return axis_adapter_sha_variant_count(db, axis, limit)

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    response = TestClient(test_app).get(
        "/api/axis/adapter-sha-variants",
        params={"axis": "overall_risk", "limit": 10},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["axes"][0]["adapter_count"] == 2
    aaa = next(
        item
        for item in payload["axes"][0]["servers"]
        if item["adapter_sha256"] == "aaa"
    )
    assert aaa["server_count"] == 2
    print("PASS")