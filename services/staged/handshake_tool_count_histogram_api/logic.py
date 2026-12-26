"""logic.py -- handshake tool-count histogram computation over the real app data layer."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


_BANDS = ("0", "1-5", "6-20", "21-100", "100+")


def _bucket_expression():
    tool_count = McpHandshakeReading.tool_count
    return case(
        (tool_count == 0, "0"),
        (tool_count.between(1, 5), "1-5"),
        (tool_count.between(6, 20), "6-20"),
        (tool_count.between(21, 100), "21-100"),
        (tool_count > 100, "100+"),
        else_="unknown",
    )


def tool_count_histogram(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return tool-count histogram rows observed during the requested day window."""
    days = max(1, min(365, int(days)))
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)

    bucket = _bucket_expression()
    window = (
        McpHandshakeReading.observed_at >= cutoff,
        McpHandshakeReading.observed_at <= now,
    )

    rows = db.execute(
        select(bucket.label("band"), func.count().label("count"))
        .where(*window)
        .group_by(bucket)
    ).all()

    counts = {str(band): int(count) for band, count in rows}
    bands = [{"band": band, "count": counts.get(band, 0)} for band in _BANDS]

    unknown_count = counts.get("unknown", 0)
    if unknown_count:
        bands.append({"band": "unknown", "count": unknown_count})

    total = db.execute(
        select(func.count()).where(*window)
    ).scalar_one()

    servers_with_readings = db.execute(
        select(func.count(func.distinct(McpHandshakeReading.server_id))).where(*window)
    ).scalar_one()

    return {
        "days": days,
        "bands": bands,
        "total": int(total or 0),
        "servers_with_readings": int(servers_with_readings or 0),
    }


get_tool_count_histogram = tool_count_histogram


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)
    McpHandshakeReading.__table__.create(engine)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="self-test-1",
                    read_date=date.today(),
                    observed_at=now,
                    tool_count=0,
                ),
                McpHandshakeReading(
                    server_id="self-test-2",
                    read_date=date.today(),
                    observed_at=now,
                    tool_count=3,
                ),
                McpHandshakeReading(
                    server_id="self-test-3",
                    read_date=date.today(),
                    observed_at=now,
                    tool_count=12,
                ),
                McpHandshakeReading(
                    server_id="self-test-4",
                    read_date=date.today(),
                    observed_at=now,
                    tool_count=250,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/handshake/tool-count-histogram")
    def histogram_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return tool_count_histogram(db, days)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/handshake/tool-count-histogram", params={"days": 30})

    assert response.status_code == 200
    payload = response.json()
    nonzero = [band for band in payload["bands"] if band["count"] > 0]
    assert len(nonzero) == 4
    assert {band["band"]: band["count"] for band in nonzero} == {
        "0": 1,
        "1-5": 1,
        "6-20": 1,
        "100+": 1,
    }
    assert payload["total"] == 4
    print("PASS")


if __name__ == "__main__":
    _self_test()