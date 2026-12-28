from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Generator, List, Tuple

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, MetaData, String, Table, Text, create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.db import get_session
from app.models import McpToolListSnapshot


router = APIRouter(prefix="/api", tags=["tool-snapshot-param-depth-profile"])


BUCKET_NAMES = ["none", "1", "2-4", "5-9", "10+"]


class ParamDepthBucket(BaseModel):
    bucket: str
    count: int


class ParamDepthServer(BaseModel):
    server_id: str
    avg_params: float
    tool_count: int


class ParamDepthProfileResponse(BaseModel):
    buckets: List[ParamDepthBucket]
    total_tools: int
    top_servers: List[ParamDepthServer]
    generated_at: str


def _parameter_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, (str, bytes, bytearray)):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return 0
    if isinstance(value, list):
        return len(value)
    return 0


def _bucket_for_count(count: int) -> str:
    if count == 0:
        return "none"
    if count == 1:
        return "1"
    if count <= 4:
        return "2-4"
    if count <= 9:
        return "5-9"
    return "10+"


def _observed_sort_value(value: Any) -> float:
    if value is None:
        return float("-inf")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.timestamp()
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            return float("-inf")
    return float("-inf")


def _newest_tool_rows(rows: Any) -> List[Tuple[Any, ...]]:
    newest: Dict[Tuple[Any, Any, Any], Tuple[Any, ...]] = {}

    for row in rows:
        values = tuple(row)
        server_id, tool_name, tool_sha256, param_names, observed_at = values[:5]
        key = (server_id, tool_name, tool_sha256)
        previous = newest.get(key)
        if previous is None:
            newest[key] = values
            continue

        previous_observed_at = previous[4]
        if _observed_sort_value(observed_at) >= _observed_sort_value(previous_observed_at):
            newest[key] = values

    return list(newest.values())


@router.get(
    "/tools/param-depth-profile",
    response_model=ParamDepthProfileResponse,
    summary="Profile MCP tool parameter declaration depth",
)
def get_param_depth_profile(
    session: Session = Depends(get_session),
) -> ParamDepthProfileResponse:
    statement = select(
        McpToolListSnapshot.server_id,
        McpToolListSnapshot.tool_name,
        McpToolListSnapshot.tool_sha256,
        McpToolListSnapshot.param_names,
        McpToolListSnapshot.observed_at,
    )

    rows = session.execute(statement).all()
    tools = _newest_tool_rows(rows)

    bucket_counts = {name: 0 for name in BUCKET_NAMES}
    server_parameter_totals: Dict[Any, int] = {}
    server_tool_counts: Dict[Any, int] = {}

    for row in tools:
        server_id, tool_name, tool_sha256, param_names, observed_at = row[:5]
        parameter_count = _parameter_count(param_names)
        bucket_counts[_bucket_for_count(parameter_count)] += 1
        server_parameter_totals[server_id] = (
            server_parameter_totals.get(server_id, 0) + parameter_count
        )
        server_tool_counts[server_id] = server_tool_counts.get(server_id, 0) + 1

    top_servers: List[ParamDepthServer] = []
    for server_id, tool_count in server_tool_counts.items():
        average = server_parameter_totals[server_id] / tool_count
        top_servers.append(
            ParamDepthServer(
                server_id=str(server_id),
                avg_params=round(average, 2),
                tool_count=tool_count,
            )
        )

    top_servers.sort(key=lambda item: (-item.avg_params, item.server_id))
    top_servers = top_servers[:10]

    return ParamDepthProfileResponse(
        buckets=[
            ParamDepthBucket(bucket=bucket, count=bucket_counts[bucket])
            for bucket in BUCKET_NAMES
        ],
        total_tools=len(tools),
        top_servers=top_servers,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


def _run_self_test() -> None:
    metadata = MetaData()
    local_table = Table(
        "mcp_tool_list_snapshots",
        metadata,
        Column("server_id", String, primary_key=True),
        Column("tool_name", String, primary_key=True),
        Column("param_names", Text),
        Column("tool_sha256", String, primary_key=True),
        Column("observed_at", DateTime),
        Column("read_date", String),
    )

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(engine)
    local_session_factory = sessionmaker(bind=engine)

    seeded_rows = [
        {
            "server_id": "server-a",
            "tool_name": "empty-tool",
            "param_names": json.dumps([]),
            "tool_sha256": "sha-empty",
            "observed_at": datetime(2024, 1, 1, tzinfo=timezone.utc),
            "read_date": "2024-01-01",
        },
        {
            "server_id": "server-a",
            "tool_name": "one-param-tool",
            "param_names": json.dumps(["query"]),
            "tool_sha256": "sha-one",
            "observed_at": datetime(2024, 1, 1, tzinfo=timezone.utc),
            "read_date": "2024-01-01",
        },
        {
            "server_id": "server-b",
            "tool_name": "three-param-tool",
            "param_names": json.dumps(["query", "limit", "cursor"]),
            "tool_sha256": "sha-three",
            "observed_at": datetime(2024, 1, 1, tzinfo=timezone.utc),
            "read_date": "2024-01-01",
        },
        {
            "server_id": "server-b",
            "tool_name": "twelve-param-tool",
            "param_names": json.dumps(
                [f"param-{index}" for index in range(12)]
            ),
            "tool_sha256": "sha-twelve",
            "observed_at": datetime(2024, 1, 1, tzinfo=timezone.utc),
            "read_date": "2024-01-01",
        },
    ]

    with local_session_factory() as session:
        session.execute(local_table.insert(), seeded_rows)
        session.commit()

    def override_get_session() -> Generator[Session, None, None]:
        with local_session_factory() as session:
            yield session

    from fastapi import FastAPI

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/tools/param-depth-profile")
        assert response.status_code == 200, response.text
        payload = response.json()

    bucket_map = {entry["bucket"]: entry["count"] for entry in payload["buckets"]}
    assert sum(bucket_map.values()) == payload["total_tools"]
    assert payload["total_tools"] == len(seeded_rows)
    assert bucket_map["none"] == 1
    assert bucket_map["1"] == 1
    assert bucket_map["2-4"] == 1
    assert bucket_map["10+"] == 1
    assert payload["top_servers"]
    assert any(
        server["server_id"] == "server-b"
        and server["tool_count"] == 2
        and server["avg_params"] == 7.5
        for server in payload["top_servers"]
    )

    print("PASS")


if __name__ == "__main__":
    _run_self_test()