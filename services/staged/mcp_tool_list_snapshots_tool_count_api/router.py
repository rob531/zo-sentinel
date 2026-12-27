from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import tool_count_metrics

router = APIRouter(prefix="/api", tags=["mcp-tool-snapshots"])


class ToolCountBucket(BaseModel):
    bucket: str
    count: int


class AnnotationFlags(BaseModel):
    destructive: int
    open_world: int
    writable: int


class ToolCountResponse(BaseModel):
    servers: int
    tool_count_buckets: list[ToolCountBucket]
    distinct_tools: int
    avg_params_per_tool: float
    max_params_per_tool: int
    annotation_flags: AnnotationFlags


@router.get(
    "/tool-snapshots/tool-count",
    response_model=ToolCountResponse,
)
def get_tool_count(db: Session = Depends(get_session)) -> ToolCountResponse:
    result = tool_count_metrics(db)
    return ToolCountResponse(**result)


def _run_self_test() -> None:
    app = FastAPI()
    app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_session] = override_get_session

    rows: list[dict[str, Any]] = []
    row_id = 1
    for server_id, tool_count in ((101, 1), (102, 3), (103, 7)):
        for index in range(tool_count):
            rows.append(
                {
                    "id": row_id,
                    "server_id": server_id,
                    "read_date": date.today(),
                    "tool_name": f"server_{server_id}_tool_{index}",
                    "title": f"Tool {index}",
                    "description": "Self-test tool",
                    "param_names": [f"param_{index}"],
                    "annotations": {},
                    "tool_sha256": f"sha_{row_id}",
                    "source": "self-test",
                    "observed_at": datetime.now(timezone.utc),
                }
            )
            row_id += 1

    with testing_session() as db:
        db.add_all(McpToolListSnapshot(**row) for row in rows)
        db.commit()

    with TestClient(app) as client:
        response = client.get("/api/tool-snapshots/tool-count")
        assert response.status_code == 200
        payload = response.json()

    buckets = {
        item["bucket"]: item["count"]
        for item in payload["tool_count_buckets"]
    }
    assert buckets["2-5"] == 1
    assert buckets["6-15"] == 1
    assert payload["distinct_tools"] == 11
    assert isinstance(payload["avg_params_per_tool"], float)
    assert payload["avg_params_per_tool"] >= 0

    print("PASS")


if __name__ == "__main__":
    _run_self_test()