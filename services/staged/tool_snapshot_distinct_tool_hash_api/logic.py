"""Data/computation layer for the distinct tool hash summary service."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def distinct_tool_hash_summary(db: Session) -> Dict[str, object]:
    """Return per-read-date distinct tool hash and tool name counts."""
    rows = db.execute(
        select(
            McpToolListSnapshot.read_date,
            func.count(func.distinct(McpToolListSnapshot.tool_sha256)),
            func.count(func.distinct(McpToolListSnapshot.tool_name)),
        )
        .group_by(McpToolListSnapshot.read_date)
        .order_by(McpToolListSnapshot.read_date)
    ).all()

    days = []
    for read_date, distinct_hashes, distinct_names in rows:
        hash_count = int(distinct_hashes)
        name_count = int(distinct_names)
        days.append(
            {
                "read_date": read_date,
                "distinct_tool_hashes": hash_count,
                "distinct_tool_names": name_count,
                "hash_to_name_ratio": (hash_count / name_count) if name_count else 0.0,
            }
        )

    return {"days": days}


if __name__ == "__main__":
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)

    with Session(engine) as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=1,
                    read_date=date(2024, 1, 1),
                    tool_name="alpha",
                    tool_sha256="hash-a",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=1,
                    read_date=date(2024, 1, 1),
                    tool_name="beta",
                    tool_sha256="hash-a",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=1,
                    read_date=date(2024, 1, 1),
                    tool_name="gamma",
                    tool_sha256="hash-b",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=1,
                    read_date=date(2024, 1, 2),
                    tool_name="delta",
                    tool_sha256="hash-c",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

        self_test_app = FastAPI()

        @self_test_app.get("/api/tools/distinct-tool-hash-summary")
        def summary_endpoint(db: Session = Depends(get_session)):
            return distinct_tool_hash_summary(db)

        def override_get_session():
            with Session(engine) as session:
                yield session

        self_test_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(self_test_app).get(
            "/api/tools/distinct-tool-hash-summary"
        )
        assert response.status_code == 200
        first_day = response.json()["days"][0]
        assert first_day["distinct_tool_hashes"] == 2
        assert first_day["distinct_tool_names"] == 3

    print("PASS")