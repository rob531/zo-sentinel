"""Logic for the handshake status divergence service."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def handshake_status_divergence(db: Session) -> Dict[str, object]:
    """Return handshake status combinations and the number of diverged readings."""
    rows = db.execute(
        select(
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            func.count().label("count"),
        )
        .group_by(
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
        )
        .order_by(
            func.count().desc(),
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
        )
    ).all()

    combinations: List[Dict[str, int]] = []
    total = 0
    diverged = 0

    for init_status, tools_status, count in rows:
        init_value = int(init_status)
        tools_value = int(tools_status)
        count_value = int(count)
        combinations.append(
            {
                "init_status": init_value,
                "tools_status": tools_value,
                "count": count_value,
            }
        )
        total += count_value
        if init_value == 200 and tools_value != 200:
            diverged += count_value

    return {
        "total": total,
        "combinations": combinations,
        "diverged": diverged,
    }


def _self_test() -> None:
    from datetime import date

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
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=date(2024, 1, 1),
                    server_id="server-1",
                    init_status=200,
                    tools_status=200,
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=date(2024, 1, 1),
                    server_id="server-2",
                    init_status=200,
                    tools_status=200,
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=date(2024, 1, 1),
                    server_id="server-3",
                    init_status=200,
                    tools_status=401,
                ),
                McpHandshakeReading(
                    id=4,
                    read_date=date(2024, 1, 1),
                    server_id="server-4",
                    init_status=500,
                    tools_status=500,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_get_session():
        with session_factory() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/status-divergence")
    def status_divergence(db: Session = Depends(get_session)):
        return handshake_status_divergence(db)

    response = TestClient(test_app).get("/api/handshake/status-divergence")
    payload = response.json()

    assert response.status_code == 200
    assert payload["total"] == 4
    assert payload["diverged"] == 1
    assert len(payload["combinations"]) == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()