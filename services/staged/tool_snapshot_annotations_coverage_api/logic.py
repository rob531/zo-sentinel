"""Annotation coverage computation for MCP tool-list snapshots."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

router = APIRouter()
TOP_SERVER_COUNT = 20


class ServerAnnotationCoverage(BaseModel):
    server_id: str
    tool_count: int
    annotated: int
    coverage_ratio: float


class AnnotationCoverageResponse(BaseModel):
    total_tool_rows: int
    with_annotations: int
    with_hints: int
    with_param_names: int
    with_description: int
    coverage_ratio: float
    by_server: List[ServerAnnotationCoverage] = Field(default_factory=list)
    generated_at: str


def _json_value(value: Any, expected_type: type) -> Optional[Any]:
    if isinstance(value, expected_type):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
        return decoded if isinstance(decoded, expected_type) else None
    return None


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return bool(value)
    return True


def _has_safety_hint(annotations: Dict[str, Any]) -> bool:
    for key, value in annotations.items():
        normalized = "".join(character for character in str(key).lower() if character.isalnum())
        if normalized in {
            "destructivehint",
            "readonlyhint",
            "destructive",
            "readonly",
        } and _has_value(value):
            return True
    return False


def build_annotation_coverage(
    db: Session, top_n: int = TOP_SERVER_COUNT
) -> AnnotationCoverageResponse:
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.title,
            McpToolListSnapshot.description,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.observed_at,
        )
    ).all()

    total_tool_rows = len(rows)
    with_annotations = 0
    with_hints = 0
    with_param_names = 0
    with_description = 0
    server_counts: Dict[str, Dict[str, int]] = {}

    for row in rows:
        annotations = _json_value(row.annotations, dict)
        if isinstance(annotations, dict) and annotations:
            with_annotations += 1
            if _has_safety_hint(annotations):
                with_hints += 1

        param_names = _json_value(row.param_names, list)
        if isinstance(param_names, list) and param_names:
            with_param_names += 1

        if isinstance(row.description, str) and row.description.strip():
            with_description += 1

        server_id = str(row.server_id) if row.server_id is not None else "unknown"
        aggregate = server_counts.setdefault(
            server_id, {"tool_count": 0, "annotated": 0}
        )
        aggregate["tool_count"] += 1
        if isinstance(annotations, dict) and annotations:
            aggregate["annotated"] += 1

    ordered_servers = sorted(
        server_counts.items(),
        key=lambda item: (-item[1]["tool_count"], item[0]),
    )[: max(0, top_n)]

    by_server = [
        ServerAnnotationCoverage(
            server_id=server_id,
            tool_count=counts["tool_count"],
            annotated=counts["annotated"],
            coverage_ratio=(
                counts["annotated"] / counts["tool_count"]
                if counts["tool_count"]
                else 0.0
            ),
        )
        for server_id, counts in ordered_servers
    ]

    return AnnotationCoverageResponse(
        total_tool_rows=total_tool_rows,
        with_annotations=with_annotations,
        with_hints=with_hints,
        with_param_names=with_param_names,
        with_description=with_description,
        coverage_ratio=(
            with_annotations / total_tool_rows if total_tool_rows else 0.0
        ),
        by_server=by_server,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


@router.get(
    "/tool-snapshots/annotation-coverage",
    response_model=AnnotationCoverageResponse,
)
def get_annotation_coverage(
    db: Session = Depends(get_session),
) -> AnnotationCoverageResponse:
    return build_annotation_coverage(db)


if __name__ == "__main__":
    from fastapi import FastAPI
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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    observed_at = datetime.now(timezone.utc)
    read_date = observed_at
    seed_rows = [
        McpToolListSnapshot(
            id=1,
            server_id="server-a",
            read_date=read_date,
            observed_at=observed_at,
            tool_name="tool-1",
            title="Tool 1",
            description="First tool",
            param_names=["input"],
            annotations=None,
        ),
        McpToolListSnapshot(
            id=2,
            server_id="server-a",
            read_date=read_date,
            observed_at=observed_at,
            tool_name="tool-2",
            title="Tool 2",
            description="",
            param_names=[],
            annotations={},
        ),
        McpToolListSnapshot(
            id=3,
            server_id="server-a",
            read_date=read_date,
            observed_at=observed_at,
            tool_name="tool-3",
            title="Tool 3",
            description="Third tool",
            param_names=[],
            annotations={"readOnlyHint": True},
        ),
        McpToolListSnapshot(
            id=4,
            server_id="server-b",
            read_date=read_date,
            observed_at=observed_at,
            tool_name="tool-4",
            title="Tool 4",
            description="Fourth tool",
            param_names=["query"],
            annotations={"destructiveHint": False},
        ),
        McpToolListSnapshot(
            id=5,
            server_id="server-b",
            read_date=read_date,
            observed_at=observed_at,
            tool_name="tool-5",
            title="Tool 5",
            description="Fifth tool",
            param_names=[],
            annotations="not-json",
        ),
    ]

    with SessionLocal() as session:
        session.add_all(seed_rows)
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/tool-snapshots/annotation-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_tool_rows"] == 5
        assert payload["with_annotations"] == 2
        assert payload["with_hints"] == 2
        assert payload["with_param_names"] == 2
        assert payload["with_description"] == 4
        assert 0.0 <= payload["coverage_ratio"] <= 1.0
        assert len(payload["by_server"]) == 2

    print("PASS")