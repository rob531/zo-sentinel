"""Compute tool parameter-annotation depth from real application snapshots."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, Iterable, Mapping, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _decode_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _parameter_count(value: Any) -> int:
    value = _decode_json(value)
    if isinstance(value, Mapping):
        return len(value)
    if isinstance(value, (list, tuple, set)):
        return len(value)
    return 0


def _has_annotations(value: Any) -> bool:
    value = _decode_json(value)
    return isinstance(value, Mapping) and bool(value)


def tool_param_annotation_depth(db: Session) -> Dict[str, Any]:
    """Return per-server parameter and annotation coverage for tool snapshots."""
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.annotations,
        )
    ).all()

    grouped: Dict[str, list[Tuple[int, bool]]] = {}
    for server_id, param_names, annotations in rows:
        key = str(server_id)
        grouped.setdefault(key, []).append(
            (_parameter_count(param_names), _has_annotations(annotations))
        )

    servers: list[Dict[str, Any]] = []
    total_tools = 0
    for server_id in sorted(grouped):
        tools = grouped[server_id]
        tool_count = len(tools)
        total_tools += tool_count
        annotated_tools = sum(1 for _, annotated in tools if annotated)
        servers.append(
            {
                "server_id": server_id,
                "tools": tool_count,
                "avg_params": float(
                    sum(count for count, _ in tools) / tool_count
                ),
                "max_params": max((count for count, _ in tools), default=0),
                "annotated_tools": annotated_tools,
                "annotated_share": float(annotated_tools / tool_count),
            }
        )

    return {
        "servers": servers,
        "totals": {"servers": len(servers), "tools": total_tools},
    }


def get_tool_param_annotation_depth(db: Session) -> Dict[str, Any]:
    return tool_param_annotation_depth(db)


def compute_tool_param_annotation_depth(db: Session) -> Dict[str, Any]:
    return tool_param_annotation_depth(db)


def compute_param_annotation_depth(db: Session) -> Dict[str, Any]:
    return tool_param_annotation_depth(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)()

    local_session.add_all(
        [
            McpToolListSnapshot(
                read_date=date.today(),
                server_id="annotated-server",
                tool_name="search",
                param_names=["query", "limit"],
                annotations={"purpose": "Search indexed records"},
            ),
            McpToolListSnapshot(
                read_date=date.today(),
                server_id="annotated-server",
                tool_name="fetch",
                param_names=["url"],
                annotations={"purpose": "Fetch a record"},
            ),
            McpToolListSnapshot(
                read_date=date.today(),
                server_id="unannotated-server",
                tool_name="execute",
                param_names=["command"],
                annotations={},
            ),
        ]
    )
    local_session.commit()

    that_app = FastAPI()

    def override_get_session() -> Iterable[Session]:
        yield local_session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tools/param-annotation-depth")
    def param_annotation_depth(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return tool_param_annotation_depth(db)

    response = TestClient(that_app).get("/api/tools/param-annotation-depth")
    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["tools"] == 3
    by_server = {item["server_id"]: item for item in payload["servers"]}
    assert by_server["annotated-server"]["annotated_share"] == 1.0
    assert by_server["unannotated-server"]["annotated_share"] == 0.0
    print("PASS")