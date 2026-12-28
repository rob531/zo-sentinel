"""logic.py -- handshake initialization status profile computation over the real data layer."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading


def init_status_profile(db: Session) -> Dict[str, List[Dict[str, int]]]:
    """Return handshake status buckets and totals from the real application store."""
    rows = db.execute(
        select(
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            func.count(),
        )
        .group_by(McpHandshakeReading.init_status, McpHandshakeReading.tools_status)
        .order_by(
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
        )
    ).all()

    buckets: List[Dict[str, int]] = []
    totals_by_init: Dict[int, int] = {}

    for init_status, tools_status, count in rows:
        count = int(count)
        buckets.append(
            {
                "init_status": int(init_status),
                "tools_status": int(tools_status),
                "count": count,
            }
        )
        totals_by_init[int(init_status)] = totals_by_init.get(int(init_status), 0) + count

    totals = [
        {"init_status": init_status, "count": count}
        for init_status, count in sorted(totals_by_init.items())
    ]
    return {"buckets": buckets, "totals": totals}


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    init_status=200,
                    tools_status=200,
                    read_date=datetime.now(timezone.utc),
                    server_id="self-test-1",
                ),
                McpHandshakeReading(
                    init_status=200,
                    tools_status=200,
                    read_date=datetime.now(timezone.utc),
                    server_id="self-test-2",
                ),
                McpHandshakeReading(
                    init_status=200,
                    tools_status=0,
                    read_date=datetime.now(timezone.utc),
                    server_id="self-test-3",
                ),
                McpHandshakeReading(
                    init_status=500,
                    tools_status=0,
                    read_date=datetime.now(timezone.utc),
                    server_id="self-test-4",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/init-status-profile")
    def endpoint(db: Session = Depends(get_session)):
        return init_status_profile(db)

    response = TestClient(test_app).get("/api/handshake/init-status-profile")
    assert response.status_code == 200
    payload = response.json()
    assert sum(item["count"] for item in payload["totals"]) == 4
    assert any(
        item["init_status"] == 200
        and item["tools_status"] == 200
        and item["count"] == 2
        for item in payload["buckets"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()