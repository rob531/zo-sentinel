"""logic.py -- source mix computation for MCP handshake readings."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading


def compute_source_mix(db_session: Session, limit: int = 50) -> Dict[str, object]:
    """Return the source distribution of the real handshake readings table."""
    rows = db_session.execute(
        select(
            McpHandshakeReading.source,
            func.count(McpHandshakeReading.id),
        )
        .group_by(McpHandshakeReading.source)
    ).all()

    buckets = [
        {"source": source if source is not None else "unknown", "count": int(count)}
        for source, count in rows
    ]
    buckets.sort(key=lambda bucket: (-bucket["count"], bucket["source"]))

    total = sum(bucket["count"] for bucket in buckets)
    distinct = len(buckets)
    if limit > 0:
        buckets = buckets[:limit]

    for bucket in buckets:
        bucket["pct"] = (
            round(bucket["count"] * 100.0 / total, 2) if total else 0.0
        )

    return {
        "total": total,
        "distinct": distinct,
        "mix": buckets,
    }


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)

    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id=1,
                read_date=datetime.now(timezone.utc),
                source="scanner",
            ),
            McpHandshakeReading(
                id=2,
                server_id=1,
                read_date=datetime.now(timezone.utc),
                source="scanner",
            ),
            McpHandshakeReading(
                id=3,
                server_id=1,
                read_date=datetime.now(timezone.utc),
                source="manual",
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()

    @test_app.get("/api/handshake-readings/source-mix")
    def source_mix(db_session: Session = Depends(get_session)):
        return compute_source_mix(db_session)

    def override_session():
        yield session

    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake-readings/source-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["distinct"] == 2
        assert payload["mix"][0]["count"] == 2

    session.close()
    engine.dispose()
    print("PASS")