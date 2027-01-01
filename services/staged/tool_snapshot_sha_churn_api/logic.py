"""logic.py -- tool snapshot SHA churn computation for the read-only API."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _timestamp(value: Any) -> float:
    if value is None:
        return float("-inf")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.timestamp()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp()
    return float("-inf")


def _observation_key(row: McpToolListSnapshot) -> Tuple[float, float, int]:
    return (
        _timestamp(row.observed_at),
        _timestamp(row.read_date),
        int(row.id or 0),
    )


def _bucket(distinct_shas: int) -> str | None:
    if distinct_shas == 1:
        return "1"
    if distinct_shas == 2:
        return "2"
    if 3 <= distinct_shas <= 5:
        return "3-5"
    if distinct_shas >= 6:
        return "6+"
    return None


def compute_sha_churn(db: Session) -> Dict[str, Any]:
    """Compute per-server SHA churn and the global distinct-SHA histogram."""
    rows = list(db.execute(select(McpToolListSnapshot)).scalars().all())

    rows_by_server: Dict[str, List[McpToolListSnapshot]] = defaultdict(list)
    for row in rows:
        rows_by_server[str(row.server_id)].append(row)

    server_results: List[Dict[str, Any]] = []
    histogram = {"1": 0, "2": 0, "3-5": 0, "6+": 0}

    for server_id, server_rows in rows_by_server.items():
        distinct_shas = {
            row.tool_sha256
            for row in server_rows
            if row.tool_sha256 is not None
        }

        rows_by_tool: Dict[str, List[McpToolListSnapshot]] = defaultdict(list)
        for row in server_rows:
            rows_by_tool[str(row.tool_name)].append(row)

        changed_tools = 0
        for tool_rows in rows_by_tool.values():
            ordered = sorted(tool_rows, key=_observation_key)
            if len(ordered) < 2:
                continue
            if ordered[0].tool_sha256 != ordered[-1].tool_sha256:
                changed_tools += 1

        bucket = _bucket(len(distinct_shas))
        if bucket is not None:
            histogram[bucket] += 1

        server_results.append(
            {
                "server_id": server_id,
                "distinct_shas": len(distinct_shas),
                "changed_tools": changed_tools,
            }
        )

    server_results.sort(
        key=lambda item: (
            -item["changed_tools"],
            -item["distinct_shas"],
            item["server_id"],
        )
    )

    return {
        "servers_analyzed": len(server_results),
        "churned_servers": sum(
            1 for item in server_results if item["changed_tools"] > 0
        ),
        "bucket_histogram": [
            {"bucket": bucket, "count": histogram[bucket]}
            for bucket in ("1", "2", "3-5", "6+")
        ],
        "top_churn": server_results[:10],
    }


get_sha_churn = compute_sha_churn
compute_sha_churn_metrics = compute_sha_churn
sha_churn = compute_sha_churn


def _self_test() -> None:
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
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id="server-1",
                    tool_name="tool-a",
                    tool_sha256="sha-a",
                    read_date=datetime(2024, 1, 1),
                    observed_at=datetime(2024, 1, 1),
                    source="test",
                ),
                McpToolListSnapshot(
                    server_id="server-2",
                    tool_name="tool-b",
                    tool_sha256="sha-b1",
                    read_date=datetime(2024, 1, 1),
                    observed_at=datetime(2024, 1, 1),
                    source="test",
                ),
                McpToolListSnapshot(
                    server_id="server-2",
                    tool_name="tool-b",
                    tool_sha256="sha-b2",
                    read_date=datetime(2024, 1, 2),
                    observed_at=datetime(2024, 1, 2),
                    source="test",
                ),
                McpToolListSnapshot(
                    server_id="server-2",
                    tool_name="tool-c",
                    tool_sha256="sha-c",
                    read_date=datetime(2024, 1, 1),
                    observed_at=datetime(2024, 1, 1),
                    source="test",
                ),
                McpToolListSnapshot(
                    server_id="server-3",
                    tool_name="tool-d",
                    tool_sha256="sha-d1",
                    read_date=datetime(2024, 1, 1),
                    observed_at=datetime(2024, 1, 1),
                    source="test",
                ),
                McpToolListSnapshot(
                    server_id="server-3",
                    tool_name="tool-d",
                    tool_sha256="sha-d2",
                    read_date=datetime(2024, 1, 2),
                    observed_at=datetime(2024, 1, 2),
                    source="test",
                ),
                McpToolListSnapshot(
                    server_id="server-3",
                    tool_name="tool-e",
                    tool_sha256="sha-e",
                    read_date=datetime(2024, 1, 1),
                    observed_at=datetime(2024, 1, 1),
                    source="test",
                ),
                McpToolListSnapshot(
                    server_id="server-3",
                    tool_name="tool-f",
                    tool_sha256="sha-f",
                    read_date=datetime(2024, 1, 1),
                    observed_at=datetime(2024, 1, 1),
                    source="test",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/tools/sha-churn")
    def sha_churn_endpoint(db: Session = Depends(get_session)):
        return compute_sha_churn(db)

    response = TestClient(test_app).get("/api/tools/sha-churn")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["servers_analyzed"] == 3, payload
    assert payload["churned_servers"] == 2, payload
    assert sum(item["count"] for item in payload["bucket_histogram"]) == 3, payload
    print("PASS")


if __name__ == "__main__":
    _self_test()