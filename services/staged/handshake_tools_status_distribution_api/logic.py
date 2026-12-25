"""Logic for the handshake tools-status distribution API."""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def distribution_tools_status(
    db: Session, read_date: Optional[str] = None
) -> Dict[str, Any]:
    """Count handshake readings by tools status and calculate each share."""
    query = select(
        McpHandshakeReading.tools_status,
        func.count(McpHandshakeReading.id),
    ).where(McpHandshakeReading.tools_status.isnot(None))

    if read_date is not None:
        query = query.where(McpHandshakeReading.read_date == read_date)

    rows = db.execute(
        query.group_by(McpHandshakeReading.tools_status)
        .order_by(McpHandshakeReading.tools_status.asc())
    ).all()

    total = sum(int(count) for _, count in rows)
    buckets = [
        {
            "tools_status": int(status),
            "count": int(count),
            "share": round(int(count) / total, 4) if total else 0.0,
        }
        for status, count in rows
    ]

    return {"total": total, "buckets": buckets}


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
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpHandshakeReading(
                read_date="2025-01-01",
                server_id="server-1",
                tools_status=0,
            ),
            McpHandshakeReading(
                read_date="2025-01-01",
                server_id="server-2",
                tools_status=0,
            ),
            McpHandshakeReading(
                read_date="2025-01-01",
                server_id="server-3",
                tools_status=0,
            ),
            McpHandshakeReading(
                read_date="2025-01-01",
                server_id="server-4",
                tools_status=1,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    test_app = FastAPI()

    @test_app.get("/api/handshake/tools-status-distribution")
    def test_distribution(
        read_date: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return distribution_tools_status(db, read_date)

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/handshake/tools-status-distribution"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 4
    assert payload["buckets"][0]["tools_status"] == 0
    assert payload["buckets"][0]["count"] == 3
    assert payload["buckets"][0]["share"] == 0.75

    print("PASS")