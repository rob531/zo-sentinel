"""logic.py -- tool parameter-count distribution service logic."""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _parameter_count(param_names: Any) -> int:
    if isinstance(param_names, (list, tuple)):
        return len(param_names)
    return 0


def param_count_distribution(db: Session) -> Dict[str, Any]:
    """Return the distribution of parameter counts across tool snapshots."""
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.param_names,
        )
    ).all()

    bands = [
        {"band": "0", "count": 0},
        {"band": "1-2", "count": 0},
        {"band": "3-5", "count": 0},
        {"band": "6-10", "count": 0},
        {"band": "11+", "count": 0},
    ]

    total_params = 0
    max_params = 0
    tools_without_params = 0
    servers = set()

    for server_id, param_names in rows:
        count = _parameter_count(param_names)
        total_params += count
        max_params = max(max_params, count)
        servers.add(server_id)

        if count == 0:
            bands[0]["count"] += 1
            tools_without_params += 1
        elif count <= 2:
            bands[1]["count"] += 1
        elif count <= 5:
            bands[2]["count"] += 1
        elif count <= 10:
            bands[3]["count"] += 1
        else:
            bands[4]["count"] += 1

    total_tools = len(rows)
    return {
        "total_tools": total_tools,
        "servers_with_tools": len(servers),
        "param_bands": bands,
        "avg_params": round(total_params / total_tools, 2) if total_tools else 0.0,
        "max_params": max_params,
        "tools_without_params": tools_without_params,
    }


tool_param_count_distribution = param_count_distribution


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    read_date=datetime.now(timezone.utc),
                    server_id="server-a",
                    tool_name="tool-zero",
                    param_names=[],
                ),
                McpToolListSnapshot(
                    read_date=datetime.now(timezone.utc),
                    server_id="server-a",
                    tool_name="tool-one",
                    param_names=["first"],
                ),
                McpToolListSnapshot(
                    read_date=datetime.now(timezone.utc),
                    server_id="server-b",
                    tool_name="tool-three",
                    param_names=["first", "second", "third"],
                ),
                McpToolListSnapshot(
                    read_date=datetime.now(timezone.utc),
                    server_id="server-b",
                    tool_name="tool-twelve",
                    param_names=[f"param-{index}" for index in range(12)],
                ),
                McpToolListSnapshot(
                    read_date=datetime.now(timezone.utc),
                    server_id="server-c",
                    tool_name="tool-one-b",
                    param_names=["only"],
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tool-snapshots/param-count-distribution")
    def distribution(session: Session = Depends(get_session)):
        return param_count_distribution(session)

    response = TestClient(that_app).get(
        "/api/tool-snapshots/param-count-distribution"
    )
    assert response.status_code == 200
    result = response.json()
    assert result["total_tools"] == 5
    assert result["tools_without_params"] == 1
    assert result["param_bands"][0]["band"] == "0"
    assert result["param_bands"][0]["count"] == 1
    print("PASS")