"""logic.py -- server tool-count breadth computation over the real snapshot data."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _bucket_labels(bucket_count: int) -> List[tuple[int, Optional[int], str]]:
    """Return lower bounds, upper bounds, and labels for breadth buckets."""
    if bucket_count < 1:
        bucket_count = 1

    labels: List[tuple[int, Optional[int], str]] = [(1, 1, "1")]
    if bucket_count == 1:
        return labels

    labels.append((2, 2, "2"))
    if bucket_count == 2:
        return labels

    lower = 3
    upper = 4
    while len(labels) < bucket_count:
        is_last = len(labels) == bucket_count - 1
        if is_last:
            labels.append((lower, None, f"{lower}+"))
        else:
            labels.append((lower, upper, f"{lower}-{upper}"))
            lower = upper + 1
            upper = upper * 2

    return labels


def _percentile(values: List[int], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(ordered) - 1)
    fraction = position - lower_index
    return float(ordered[lower_index] + (ordered[upper_index] - ordered[lower_index]) * fraction)


def server_tool_count_breadth(
    db: Session,
    buckets: int = 6,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute the distribution of distinct tools exposed by each server.

    Only the latest snapshot read for each server is considered. When source is
    supplied, it restricts both the snapshots considered and the latest-read
    selection to that source.
    """
    statement = select(
        McpToolListSnapshot.server_id,
        McpToolListSnapshot.tool_name,
        McpToolListSnapshot.read_date,
        McpToolListSnapshot.source,
    )
    if source is not None:
        statement = statement.where(McpToolListSnapshot.source == source)

    rows = db.execute(statement).all()

    latest_dates: Dict[str, Any] = {}
    for server_id, _tool_name, read_date, _row_source in rows:
        server_key = str(server_id)
        current_date = latest_dates.get(server_key)
        if current_date is None or read_date > current_date:
            latest_dates[server_key] = read_date

    tools_by_server: Dict[str, set[str]] = {}
    for server_id, tool_name, read_date, _row_source in rows:
        server_key = str(server_id)
        if latest_dates.get(server_key) != read_date:
            continue
        tools_by_server.setdefault(server_key, set()).add(tool_name)

    counts = [len(tools) for tools in tools_by_server.values()]
    labels = _bucket_labels(buckets)
    histogram = []
    for lower, upper, label in labels:
        if upper is None:
            server_count = sum(lower <= count for count in counts)
        else:
            server_count = sum(lower <= count <= upper for count in counts)
        histogram.append({"bucket": label, "server_count": int(server_count)})

    total_servers = len(counts)
    summary = {
        "server_count": total_servers,
        "total_servers": total_servers,
        "median": float(_percentile(counts, 0.5)),
        "p90": float(_percentile(counts, 0.9)),
        "max": int(max(counts)) if counts else 0,
    }
    return {"buckets": histogram, "summary": summary}


compute_server_tool_count_breadth = server_tool_count_breadth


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
    TestSession = sessionmaker(bind=test_engine)

    test_session = TestSession()
    test_session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-a",
                tool_name="tool-a",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-b",
                tool_name="tool-b",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-b",
                tool_name="tool-c",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
            McpToolListSnapshot(
                id=4,
                server_id="server-c",
                tool_name="tool-d",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
            McpToolListSnapshot(
                id=5,
                server_id="server-c",
                tool_name="tool-e",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
            McpToolListSnapshot(
                id=6,
                server_id="server-c",
                tool_name="tool-f",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
            McpToolListSnapshot(
                id=7,
                server_id="server-c",
                tool_name="tool-g",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
            McpToolListSnapshot(
                id=8,
                server_id="server-c",
                tool_name="tool-h",
                read_date=date(2024, 1, 1),
                source="registry",
            ),
        ]
    )
    test_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/tools/server-tool-count-breadth")
    def server_tool_count_breadth_endpoint(
        buckets: int = 6,
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return server_tool_count_breadth(db, buckets=buckets, source=source)

    that_app.dependency_overrides[get_session] = lambda: test_session
    response = TestClient(that_app).get("/api/tools/server-tool-count-breadth")
    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["total_servers"] == 3
    assert payload["summary"]["max"] == 5
    assert sum(item["server_count"] for item in payload["buckets"]) == 3
    print("PASS")