"""Data and computation layer for MCP tool annotation coverage."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import Integer, Text, case, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _coverage(annotated_tools: int, total_tools: int) -> float:
    if not total_tools:
        return 0.0
    return round(annotated_tools / total_tools, 4)


def annotations_coverage(db: Session) -> Dict[str, Any]:
    """Compute distinct-tool annotation coverage across snapshot servers."""
    dialect = db.get_bind().dialect.name

    if dialect == "postgresql":
        annotations_nonempty = (
            func.json_type(McpToolListSnapshot.annotations) == "object"
        ) & (func.json_object_length(McpToolListSnapshot.annotations) > 0)
    else:
        annotations_nonempty = (
            func.json_type(McpToolListSnapshot.annotations) == "object"
        ) & (func.length(func.json(McpToolListSnapshot.annotations)) > 2)

    parameters_declared = (
        func.json_type(McpToolListSnapshot.param_names) == "array"
    ) & (func.json_array_length(McpToolListSnapshot.param_names) > 0)

    annotated_tool = case(
        (annotations_nonempty, McpToolListSnapshot.tool_name),
        else_=None,
    )
    parameter_tool = case(
        (parameters_declared, McpToolListSnapshot.tool_name),
        else_=None,
    )

    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            func.count(func.distinct(McpToolListSnapshot.tool_name)),
            func.count(func.distinct(annotated_tool)),
            func.count(func.distinct(parameter_tool)),
        )
        .group_by(McpToolListSnapshot.server_id)
        .order_by(McpToolListSnapshot.server_id)
    ).all()

    servers: list[Dict[str, Any]] = []
    total_tools = 0
    total_annotated_tools = 0

    for server_id, tools, annotated_tools, _parameter_tools in rows:
        tools = int(tools or 0)
        annotated_tools = int(annotated_tools or 0)
        total_tools += tools
        total_annotated_tools += annotated_tools
        servers.append(
            {
                "server_id": str(server_id),
                "tools": tools,
                "annotated_tools": annotated_tools,
                "coverage": _coverage(annotated_tools, tools),
            }
        )

    return {
        "totals": {
            "servers": len(servers),
            "tools": total_tools,
            "annotated_tools": total_annotated_tools,
            "annotated_ratio": _coverage(total_annotated_tools, total_tools),
        },
        "servers": servers,
    }


get_annotations_coverage = annotations_coverage
build_annotations_coverage = annotations_coverage
compute_annotations_coverage = annotations_coverage


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as TestSession
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    now = datetime.now(timezone.utc)

    with TestSession(engine) as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id="server-a",
                    tool_name="alpha-tool",
                    annotations={"readOnlyHint": True},
                    param_names=["query"],
                    observed_at=now,
                    read_date=now,
                ),
                McpToolListSnapshot(
                    server_id="server-a",
                    tool_name="beta-tool",
                    annotations={},
                    param_names=[],
                    observed_at=now,
                    read_date=now,
                ),
                McpToolListSnapshot(
                    server_id="server-b",
                    tool_name="gamma-tool",
                    annotations={"destructiveHint": False},
                    param_names=[],
                    observed_at=now,
                    read_date=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/tools/annotations-coverage")
    def coverage_endpoint(db: Session = Depends(get_session)):
        return annotations_coverage(db)

    def override_get_session():
        with TestSession(engine) as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    try:
        response = TestClient(test_app).get("/api/tools/annotations-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["servers"] == 2
        assert payload["totals"]["tools"] == 3
        assert payload["totals"]["annotated_tools"] == 2
        assert payload["totals"]["annotated_ratio"] == 0.6667
        server_a = next(
            item for item in payload["servers"] if item["server_id"] == "server-a"
        )
        assert server_a["tools"] == 2
        assert server_a["annotated_tools"] == 1
        assert server_a["coverage"] == 0.5
    finally:
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()