"""Data and computation for the MCP handshake tool-count distribution endpoint."""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


_BUCKETS = ("0", "1-5", "6-20", "21-100", "100+")


def tool_count_distribution(db: Session) -> Dict[str, object]:
    """Return the tool-count histogram and summary statistics."""
    tool_count = McpHandshakeReading.tool_count
    server_id = McpHandshakeReading.server_id

    bucket = case(
        (tool_count.is_(None), "0"),
        (tool_count == 0, "0"),
        (tool_count.between(1, 5), "1-5"),
        (tool_count.between(6, 20), "6-20"),
        (tool_count.between(21, 100), "21-100"),
        (tool_count > 100, "100+"),
        else_="0",
    )

    summary = db.execute(
        select(
            func.count(McpHandshakeReading.id),
            func.count(func.distinct(server_id)),
            func.min(tool_count),
            func.max(tool_count),
            func.avg(tool_count),
            func.sum(case((tool_count == 0, 1), else_=0)),
        )
    ).one()

    bucket_rows = db.execute(
        select(bucket.label("bucket"), func.count().label("count")).group_by(bucket)
    ).all()
    counts = {str(row.bucket): int(row.count) for row in bucket_rows}
    buckets: List[Dict[str, object]] = [
        {"bucket": name, "count": counts.get(name, 0)} for name in _BUCKETS
    ]

    rows = int(summary[0] or 0)
    zero_count = int(summary[5] or 0)
    return {
        "rows": rows,
        "distinct_servers": int(summary[1] or 0),
        "buckets": buckets,
        "min": int(summary[2]) if summary[2] is not None else None,
        "max": int(summary[3]) if summary[3] is not None else None,
        "mean": float(summary[4]) if summary[4] is not None else None,
        "zero_tool_share": float(zero_count / rows) if rows else 0.0,
    }


get_tool_count_distribution = tool_count_distribution
compute_tool_count_distribution = tool_count_distribution


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from starlette.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)
    test_db = SessionLocal()
    try:
        for index, count in enumerate((0, 0, 3, 40, 120), start=1):
            test_db.add(
                McpHandshakeReading(
                    id=index,
                    server_id=index,
                    read_date=datetime(2024, 1, 1),
                    tool_count=count,
                )
            )
        test_db.commit()

        test_app = FastAPI()

        @test_app.get("/api/handshake/tool-count-distribution")
        def tool_count_distribution_endpoint(db: Session = Depends(get_session)):
            return tool_count_distribution(db)

        def override_get_session():
            yield test_db

        test_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(test_app).get(
            "/api/handshake/tool-count-distribution"
        )
        assert response.status_code == 200
        payload = response.json()
        assert sum(item["count"] for item in payload["buckets"]) == 5
        assert payload["zero_tool_share"] == 0.4
        assert payload["max"] == 120
        print("PASS")
    finally:
        test_db.close()
        engine.dispose()