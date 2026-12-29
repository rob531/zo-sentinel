"""logic.py -- title-length distribution over the real MCP tool snapshot table."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


BUCKETS = ("0", "1-20", "21-40", "41-80", "81-160", "161+")


def _bucket_for(length: int) -> str:
    if length == 0:
        return "0"
    if length <= 20:
        return "1-20"
    if length <= 40:
        return "21-40"
    if length <= 80:
        return "41-80"
    if length <= 160:
        return "81-160"
    return "161+"


def title_length_distribution(
    db: Session,
    days: int = 30,
    bucket: Optional[str] = None,
) -> Dict[str, Any]:
    """Return title-length statistics for the latest snapshot of each tool."""
    if days < 0:
        raise ValueError("days must be non-negative")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    ranked = (
        select(
            McpToolListSnapshot.id,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.title,
            McpToolListSnapshot.observed_at,
            func.row_number()
            .over(
                partition_by=(
                    McpToolListSnapshot.server_id,
                    McpToolListSnapshot.tool_name,
                ),
                order_by=(
                    McpToolListSnapshot.observed_at.desc(),
                    McpToolListSnapshot.id.desc(),
                ),
            )
            .label("row_number"),
        )
    ).cte("latest_tool_snapshots")

    rows = db.execute(
        select(ranked.c.title).where(
            ranked.c.row_number == 1,
            ranked.c.observed_at >= cutoff,
        )
    ).all()

    titles: List[str] = []
    untitled = 0
    for (title,) in rows:
        if title is None or not str(title).strip():
            untitled += 1
        else:
            titles.append(str(title))

    counts = {name: 0 for name in BUCKETS}
    lengths: List[int] = []
    for title in titles:
        length = len(title)
        counts[_bucket_for(length)] += 1
        lengths.append(length)

    if bucket is not None:
        if bucket not in counts:
            raise ValueError(f"unknown bucket: {bucket}")
        selected_lengths = [
            length for length in lengths if _bucket_for(length) == bucket
        ]
        counts = {bucket: counts[bucket]}
        lengths = selected_lengths

    total_titles = len(lengths)
    return {
        "days": days,
        "buckets": [
            {"bucket": name, "count": counts[name]}
            for name in counts
        ],
        "total_titles": total_titles,
        "untitled": untitled,
        "min_len": min(lengths) if lengths else 0,
        "max_len": max(lengths) if lengths else 0,
        "avg_len": (sum(lengths) / len(lengths)) if lengths else 0.0,
        "generated_at": datetime.now(timezone.utc),
    }


def get_title_length_distribution(
    db: Session,
    days: int = 30,
    bucket: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for routers and direct contract callers."""
    return title_length_distribution(db, days=days, bucket=bucket)


def compute_title_length_distribution(
    db: Session,
    days: int = 30,
    bucket: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for routers and direct contract callers."""
    return title_length_distribution(db, days=days, bucket=bucket)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    now = datetime.now(timezone.utc)
    session = SessionLocal()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-1",
                read_date=now,
                tool_name="tool-five",
                title="12345",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-1",
                read_date=now,
                tool_name="tool-twentyfive",
                title="x" * 25,
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-1",
                read_date=now,
                tool_name="tool-twohundred",
                title="x" * 200,
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="server-1",
                read_date=now,
                tool_name="tool-untitled",
                title=None,
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=5,
                server_id="server-1",
                read_date=now,
                tool_name="tool-ten",
                title="x" * 10,
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=6,
                server_id="server-1",
                read_date=now - timedelta(days=60),
                tool_name="tool-five",
                title="12345",
                observed_at=now - timedelta(days=60),
            ),
        ]
    )
    session.commit()
    session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tools/title-length")
    def title_length_endpoint(db: Session = Depends(get_session)):
        return title_length_distribution(db)

    with TestClient(that_app) as client:
        response = client.get("/api/tools/title-length")
        assert response.status_code == 200
        payload = response.json()
        assert sum(item["count"] for item in payload["buckets"]) == payload["total_titles"]
        assert payload["untitled"] == 1
        assert payload["total_titles"] == 4

    print("PASS")