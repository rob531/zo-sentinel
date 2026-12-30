"""Logic for the tool annotation matrix service."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


ToolKey = Tuple[str, str]


def _annotation_keys(value: Any) -> Iterable[str]:
    """Return annotation keys from a JSON object stored in the snapshot column."""
    if value is None:
        return ()

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return ()

    if isinstance(value, dict):
        return (str(key) for key in value.keys())

    return ()


def annotation_matrix(db: Session) -> Dict[str, Any]:
    """Build the annotation matrix from the real tool snapshot table.

    A tool is identified by its server and tool name. Repeated snapshots of the
    same tool therefore do not inflate either the tool or server counts.
    """
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.annotations,
        )
    ).all()

    tools: Set[ToolKey] = set()
    servers: Set[str] = set()
    annotation_tools: Dict[str, Set[ToolKey]] = {}
    annotation_servers: Dict[str, Set[str]] = {}

    for server_id, tool_name, annotations in rows:
        if server_id is None or tool_name is None:
            continue

        server = str(server_id)
        tool = (server, str(tool_name))
        tools.add(tool)
        servers.add(server)

        for key in _annotation_keys(annotations):
            annotation_tools.setdefault(key, set()).add(tool)
            annotation_servers.setdefault(key, set()).add(server)

    total_tools = len(tools)
    matrix = []
    for key in sorted(annotation_tools):
        tool_count = len(annotation_tools[key])
        matrix.append(
            {
                "key": key,
                "tool_count": tool_count,
                "server_count": len(annotation_servers[key]),
                "tool_pct": (tool_count / total_tools) if total_tools else 0.0,
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tool_count": total_tools,
        "server_count": len(servers),
        "annotations": matrix,
    }


def get_annotation_matrix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers that use the descriptive function name."""
    return annotation_matrix(db)


def build_annotation_matrix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers that use the builder function name."""
    return annotation_matrix(db)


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
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as test_db:
        test_db.add_all(
            [
                McpToolListSnapshot(
                    server_id="server-a",
                    tool_name="read_file",
                    read_date="2025-01-01",
                    annotations={"readOnlyHint": True},
                ),
                McpToolListSnapshot(
                    server_id="server-a",
                    tool_name="write_file",
                    read_date="2025-01-01",
                    annotations={"destructiveHint": True},
                ),
                McpToolListSnapshot(
                    server_id="server-b",
                    tool_name="list_files",
                    read_date="2025-01-01",
                    annotations={"readOnlyHint": True},
                ),
            ]
        )
        test_db.commit()

    local_app = FastAPI()

    @local_app.get("/api/tools/annotation-matrix")
    def local_annotation_matrix(db: Session = Depends(get_session)):
        return annotation_matrix(db)

    def override_get_session():
        with TestSession() as test_db:
            yield test_db

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/tools/annotation-matrix")
        assert response.status_code == 200
        payload = response.json()
        annotations = {item["key"]: item for item in payload["annotations"]}
        assert annotations["readOnlyHint"]["tool_count"] == 2
        assert annotations["readOnlyHint"]["server_count"] == 2
        assert annotations["destructiveHint"]["tool_count"] == 1
        assert annotations["destructiveHint"]["server_count"] == 1
        assert payload["tool_count"] == 3
        assert payload["server_count"] == 2
        assert all(0.0 <= item["tool_pct"] <= 1.0 for item in payload["annotations"])

    print("PASS")