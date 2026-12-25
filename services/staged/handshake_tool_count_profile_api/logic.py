"""Logic layer for the handshake tool-count profile service."""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


BUCKET_LABELS = ("0", "1-5", "6-20", "21-50", "51-100", "100+")
PROTOCOL_UNKNOWN = "unknown"


def tool_count_profile(db: Session) -> Dict[str, Any]:
    """Return tool-count buckets, protocol counts, and handshake totals."""
    total_row = db.execute(
        select(
            func.count().label("total_observations"),
            func.count(func.distinct(McpHandshakeReading.server_id)).label(
                "distinct_servers"
            ),
            func.avg(McpHandshakeReading.tool_count).label("mean_tool_count"),
        ).select_from(McpHandshakeReading)
    ).one()

    bucket_expression = case(
        (McpHandshakeReading.tool_count == 0, "0"),
        (
            McpHandshakeReading.tool_count.between(1, 5),
            "1-5",
        ),
        (
            McpHandshakeReading.tool_count.between(6, 20),
            "6-20",
        ),
        (
            McpHandshakeReading.tool_count.between(21, 50),
            "21-50",
        ),
        (
            McpHandshakeReading.tool_count.between(51, 100),
            "51-100",
        ),
        (McpHandshakeReading.tool_count > 100, "100+"),
        else_="0",
    )
    bucket_rows = db.execute(
        select(bucket_expression, func.count())
        .select_from(McpHandshakeReading)
        .group_by(bucket_expression)
    ).all()

    bucket_counts = {label: 0 for label in BUCKET_LABELS}
    for label, count in bucket_rows:
        bucket_counts[str(label)] = int(count)

    protocol_rows = db.execute(
        select(McpHandshakeReading.protocol_version, func.count())
        .select_from(McpHandshakeReading)
        .group_by(McpHandshakeReading.protocol_version)
        .order_by(McpHandshakeReading.protocol_version)
    ).all()

    protocol_versions = [
        {
            "protocol_version": version or PROTOCOL_UNKNOWN,
            "count": int(count),
        }
        for version, count in protocol_rows
    ]

    mean_tool_count = total_row.mean_tool_count
    return {
        "total_observations": int(total_row.total_observations),
        "distinct_servers": int(total_row.distinct_servers),
        "buckets": [
            {"label": label, "count": bucket_counts[label]}
            for label in BUCKET_LABELS
        ],
        "protocol_versions": protocol_versions,
        "mean_tool_count": (
            float(mean_tool_count) if mean_tool_count is not None else 0.0
        ),
    }


def get_tool_count_profile(db: Session) -> Dict[str, Any]:
    """Compatibility alias for consumers using a get-prefixed helper."""
    return tool_count_profile(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    read_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    server_id="server-a",
                    tool_count=0,
                    protocol_version="2024-11-05",
                    init_status="ready",
                    observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                ),
                McpHandshakeReading(
                    read_date=datetime(2025, 1, 2, tzinfo=timezone.utc),
                    server_id="server-a",
                    tool_count=7,
                    protocol_version="2024-11-05",
                    init_status="ready",
                    observed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                ),
                McpHandshakeReading(
                    read_date=datetime(2025, 1, 3, tzinfo=timezone.utc),
                    server_id="server-b",
                    tool_count=120,
                    protocol_version="2025-03-26",
                    init_status="ready",
                    observed_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/tool-count-profile")
    def handshake_tool_count_profile(db: Session = Depends(get_session)):
        return tool_count_profile(db)

    response = TestClient(test_app).get("/api/handshake/tool-count-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_observations"] == 3
    assert payload["distinct_servers"] == 2
    assert sum(bucket["count"] for bucket in payload["buckets"]) == 3
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["label"] == "100+"
    ) == 1
    assert payload["mean_tool_count"] == (0 + 7 + 120) / 3
    print("PASS")