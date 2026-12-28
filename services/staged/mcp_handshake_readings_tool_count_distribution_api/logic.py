"""Data and computation layer for the MCP handshake tool-count distribution API."""
from __future__ import annotations

from typing import Any, Dict, Iterator, List

from fastapi import APIRouter, Depends
from sqlalchemy import Float, case, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


BUCKET_LABELS = ("0", "1-4", "5-9", "10-24", "25-49", "50-99", "100+")


def tool_count_distribution(db: Session) -> Dict[str, Any]:
    """Return tool-count bands, unassayed count, per-source means, and total."""
    bucket = case(
        (McpHandshakeReading.tool_count == 0, "0"),
        (McpHandshakeReading.tool_count < 5, "1-4"),
        (McpHandshakeReading.tool_count < 10, "5-9"),
        (McpHandshakeReading.tool_count < 25, "10-24"),
        (McpHandshakeReading.tool_count < 50, "25-49"),
        (McpHandshakeReading.tool_count < 100, "50-99"),
        else_="100+",
    )

    bucket_rows = db.execute(
        select(bucket, func.count())
        .select_from(McpHandshakeReading)
        .where(McpHandshakeReading.tool_count.is_not(None))
        .group_by(bucket)
    ).all()
    bucket_counts = {label: 0 for label in BUCKET_LABELS}
    for label, count in bucket_rows:
        bucket_counts[label] = int(count)

    null_count = int(
        db.execute(
            select(func.count())
            .select_from(McpHandshakeReading)
            .where(McpHandshakeReading.tool_count.is_(None))
        ).scalar_one()
    )

    source_rows = db.execute(
        select(
            McpHandshakeReading.source,
            cast(
                func.avg(McpHandshakeReading.tool_count),
                Float,
            ),
            func.count(McpHandshakeReading.tool_count),
        )
        .where(McpHandshakeReading.tool_count.is_not(None))
        .group_by(McpHandshakeReading.source)
        .order_by(McpHandshakeReading.source)
    ).all()

    sources: List[Dict[str, Any]] = [
        {
            "source": source or "unknown",
            "mean_tool_count": float(mean_tool_count),
            "count": int(count),
        }
        for source, mean_tool_count, count in source_rows
    ]

    return {
        "buckets": [
            {"label": label, "count": bucket_counts[label]}
            for label in BUCKET_LABELS
        ],
        "null_count": null_count,
        "sources": sources,
        "total": sum(bucket_counts.values()) + null_count,
    }


router = APIRouter(prefix="/api", tags=["handshake"])


@router.get("/handshake/tool-count-distribution")
def read_tool_count_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return tool_count_distribution(db)


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.metadata.create_all(test_engine)
    SessionLocal = sessionmaker(bind=test_engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    source="self-test-a",
                    tool_count=0,
                ),
                McpHandshakeReading(
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    source="self-test-b",
                    tool_count=7,
                ),
                McpHandshakeReading(
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    source="self-test-b",
                    tool_count=42,
                ),
                McpHandshakeReading(
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    source="self-test-a",
                    tool_count=None,
                ),
            ]
        )
        db.commit()

    def override_session() -> Iterator[Session]:
        with SessionLocal() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_session
    that_app.include_router(router)

    response = TestClient(that_app).get(
        "/api/handshake/tool-count-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    counts = {item["label"]: item["count"] for item in payload["buckets"]}
    assert counts["0"] == 1
    assert counts["5-9"] == 1
    assert counts["25-49"] == 1
    assert payload["null_count"] == 1
    assert payload["total"] == 4
    print("PASS")


if __name__ == "__main__":
    _self_test()