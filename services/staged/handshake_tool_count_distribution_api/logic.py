from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Tuple

from fastapi import APIRouter, Depends, FastAPI, Query
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


router = APIRouter()


def tool_count_distribution(db: Session, bucket_size: int) -> Dict[str, object]:
    """Return the latest observed tool-count distribution by server."""
    bucket_size = max(1, min(100, int(bucket_size)))

    latest = (
        select(
            McpHandshakeReading.server_id,
            func.max(McpHandshakeReading.observed_at).label("latest_observed_at"),
        )
        .group_by(McpHandshakeReading.server_id)
        .subquery()
    )

    rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.tool_count,
            McpHandshakeReading.observed_at,
            McpHandshakeReading.id,
        )
        .join(
            latest,
            and_(
                McpHandshakeReading.server_id == latest.c.server_id,
                McpHandshakeReading.observed_at == latest.c.latest_observed_at,
            ),
        )
        .order_by(
            McpHandshakeReading.server_id,
            McpHandshakeReading.observed_at,
            McpHandshakeReading.id,
        )
    ).all()

    latest_by_server: Dict[object, Tuple[object, object]] = {}
    for server_id, tool_count, observed_at, reading_id in rows:
        latest_by_server[server_id] = (tool_count, reading_id)

    counts: Dict[int, int] = {}
    unscored = 0

    for server_id, (tool_count, _) in latest_by_server.items():
        if tool_count is None:
            unscored += 1
            continue
        bucket_index = int(tool_count) // bucket_size
        counts[bucket_index] = counts.get(bucket_index, 0) + 1

    buckets: List[Dict[str, object]] = []
    for bucket_index in sorted(counts):
        start = bucket_index * bucket_size
        end = start + bucket_size
        buckets.append(
            {
                "bucket": f"{start}-{end}",
                "server_count": counts[bucket_index],
            }
        )

    return {
        "bucket_size": bucket_size,
        "buckets": buckets,
        "total_servers": len(latest_by_server),
        "unscored": unscored,
    }


@router.get("/handshake/tool-count-distribution")
def handshake_tool_count_distribution(
    bucket_size: int = Query(default=5),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return tool_count_distribution(db, bucket_size)


app = FastAPI()
app.include_router(router, prefix="/api")


if __name__ == "__main__":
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
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestSession() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=now,
                    server_id="server-a",
                    tool_count=0,
                    observed_at=now,
                    source="self-test",
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=now,
                    server_id="server-b",
                    tool_count=3,
                    observed_at=now,
                    source="self-test",
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=now,
                    server_id="server-c",
                    tool_count=7,
                    observed_at=now,
                    source="self-test",
                ),
                McpHandshakeReading(
                    id=4,
                    read_date=now,
                    server_id="server-d",
                    tool_count=12,
                    observed_at=now,
                    source="self-test",
                ),
            ]
        )
        session.commit()

    client = TestClient(app)
    response = client.get("/api/handshake/tool-count-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert payload["unscored"] == 0
    assert sum(bucket["server_count"] for bucket in payload["buckets"]) == 4
    assert {bucket["bucket"] for bucket in payload["buckets"]} == {
        "0-5",
        "5-10",
        "10-15",
    }
    print("PASS")