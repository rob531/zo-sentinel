from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _non_null(values: Iterable[Any]) -> set[Any]:
    return {value for value in values if value is not None}


def build_tools_churn_payload(db: Session, limit: int = 10) -> Dict[str, Any]:
    """Compute tool-surface churn from the real handshake-reading table."""
    limit = max(1, min(50, int(limit)))
    readings = db.execute(select(McpHandshakeReading)).scalars().all()

    by_server: Dict[Any, list[McpHandshakeReading]] = {}
    for reading in readings:
        by_server.setdefault(reading.server_id, []).append(reading)

    all_tool_counts = _non_null(
        reading.tool_count for reading in readings
    )

    server_rows = []
    for server_id, server_readings in by_server.items():
        hashes = _non_null(
            reading.tools_sha256 for reading in server_readings
        )
        tool_counts = _non_null(
            reading.tool_count for reading in server_readings
        )
        read_dates = _non_null(
            reading.read_date for reading in server_readings
        )
        observed_at = [
            reading.observed_at
            for reading in server_readings
            if reading.observed_at is not None
        ]

        distinct_hashes = len(hashes)
        distinct_tool_counts = len(tool_counts)
        churn_ratio = distinct_hashes / max(1, len(read_dates))

        server_rows.append(
            {
                "server_id": server_id,
                "distinct_hashes": distinct_hashes,
                "distinct_tool_counts": distinct_tool_counts,
                "first_seen": min(observed_at) if observed_at else None,
                "last_seen": max(observed_at) if observed_at else None,
                "churn_ratio": churn_ratio,
                "_changed": distinct_hashes > 1 or distinct_tool_counts > 1,
            }
        )

    server_rows.sort(key=lambda row: (-row["distinct_hashes"], str(row["server_id"])))
    top = [
        {
            "server_id": row["server_id"],
            "distinct_hashes": row["distinct_hashes"],
            "distinct_tool_counts": row["distinct_tool_counts"],
            "first_seen": row["first_seen"],
            "last_seen": row["last_seen"],
            "churn_ratio": row["churn_ratio"],
        }
        for row in server_rows[:limit]
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "servers": len(by_server),
            "servers_with_churn": sum(
                1 for row in server_rows if row["_changed"]
            ),
            "distinct_tool_counts": len(all_tool_counts),
        },
        "top": top,
    }


def get_tools_churn(db: Session, limit: int = 10) -> Dict[str, Any]:
    return build_tools_churn_payload(db, limit)


def compute_tools_churn(db: Session, limit: int = 10) -> Dict[str, Any]:
    return build_tools_churn_payload(db, limit)


if __name__ == "__main__":
    from datetime import date, datetime as datetime_type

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

    test_db = TestSession()
    test_db.add_all(
        [
            McpHandshakeReading(
                server_id="churning",
                read_date=date(2024, 1, 1),
                observed_at=datetime_type(2024, 1, 1, tzinfo=timezone.utc),
                tools_sha256="hash-1",
                tool_count=1,
            ),
            McpHandshakeReading(
                server_id="churning",
                read_date=date(2024, 1, 2),
                observed_at=datetime_type(2024, 1, 2, tzinfo=timezone.utc),
                tools_sha256="hash-2",
                tool_count=1,
            ),
            McpHandshakeReading(
                server_id="churning",
                read_date=date(2024, 1, 3),
                observed_at=datetime_type(2024, 1, 3, tzinfo=timezone.utc),
                tools_sha256="hash-3",
                tool_count=1,
            ),
            McpHandshakeReading(
                server_id="stable",
                read_date=date(2024, 1, 1),
                observed_at=datetime_type(2024, 1, 1, tzinfo=timezone.utc),
                tools_sha256="stable-hash",
                tool_count=2,
            ),
            McpHandshakeReading(
                server_id="count-churn",
                read_date=date(2024, 1, 1),
                observed_at=datetime_type(2024, 1, 1, tzinfo=timezone.utc),
                tools_sha256="same-hash",
                tool_count=3,
            ),
            McpHandshakeReading(
                server_id="count-churn",
                read_date=date(2024, 1, 2),
                observed_at=datetime_type(2024, 1, 2, tzinfo=timezone.utc),
                tools_sha256="same-hash",
                tool_count=4,
            ),
        ]
    )
    test_db.commit()

    def override_session():
        with TestSession() as session:
            yield session

    self_app = FastAPI()
    self_app.dependency_overrides[get_session] = override_session

    @self_app.get("/api/handshakes/tools-churn")
    def tools_churn_endpoint(
        limit: int = 10,
        session: Session = Depends(get_session),
    ):
        return build_tools_churn_payload(session, limit)

    response = TestClient(self_app).get("/api/handshakes/tools-churn")
    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["servers_with_churn"] == 2

    churning = next(
        row for row in payload["top"] if row["server_id"] == "churning"
    )
    stable = next(
        row for row in payload["top"] if row["server_id"] == "stable"
    )
    assert churning["distinct_hashes"] == 3
    assert churning["churn_ratio"] == 1.0
    assert stable["distinct_hashes"] == 1
    print("PASS")
    test_db.close()
    test_engine.dispose()