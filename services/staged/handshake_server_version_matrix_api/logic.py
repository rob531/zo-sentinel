"""logic.py -- the service's data/computation layer (one concern, one file).

Builds a server-version/source matrix from the real handshake readings table.
All production data access uses the application's SQLAlchemy session and ORM.
"""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def server_version_matrix(db: Session) -> Dict[str, Any]:
    """Return reading counts and distinct-server counts by version and source."""
    server_version = func.coalesce(
        func.trim(McpHandshakeReading.server_version),
        "unknown",
    )
    source = func.coalesce(McpHandshakeReading.source, "unknown")

    totals = db.execute(
        select(
            func.count(),
            func.count(func.distinct(McpHandshakeReading.server_id)),
        ).select_from(McpHandshakeReading)
    ).one()

    rows = db.execute(
        select(
            server_version.label("server_version"),
            source.label("source"),
            func.count().label("readings"),
            func.count(func.distinct(McpHandshakeReading.server_id)).label(
                "distinct_servers"
            ),
        )
        .select_from(McpHandshakeReading)
        .group_by(server_version, source)
        .order_by(server_version, source)
    ).all()

    cells = [
        {
            "server_version": str(version),
            "source": str(cell_source),
            "readings": int(readings),
            "distinct_servers": int(distinct_servers),
        }
        for version, cell_source, readings, distinct_servers in rows
    ]

    return {
        "total_readings": int(totals[0]),
        "distinct_servers": int(totals[1]),
        "cells": cells,
    }


get_server_version_matrix = server_version_matrix


def _self_test() -> None:
    from datetime import date, datetime, timezone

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
    McpHandshakeReading.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-a",
                    read_date=date(2025, 1, 1),
                    server_name="Server A",
                    server_version=" 1.0 ",
                    protocol_version="2025-03-26",
                    tool_count=3,
                    source="registry",
                    observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                ),
                McpHandshakeReading(
                    server_id="server-b",
                    read_date=date(2025, 1, 1),
                    server_name="Server B",
                    server_version="1.0",
                    protocol_version="2025-03-26",
                    tool_count=4,
                    source="runtime",
                    observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                ),
                McpHandshakeReading(
                    server_id="server-a",
                    read_date=date(2025, 1, 2),
                    server_name="Server A",
                    server_version="2.0",
                    protocol_version="2025-03-26",
                    tool_count=5,
                    source="runtime",
                    observed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with session_factory() as db:
            yield db

    test_app = FastAPI()

    @test_app.get("/api/handshake/server-version-matrix")
    def handshake_server_version_matrix(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return server_version_matrix(db)

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/handshake/server-version-matrix"
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_readings"] == 3, payload
    assert payload["distinct_servers"] == 2, payload
    assert any(cell["readings"] > 0 for cell in payload["cells"]), payload

    print("PASS")


if __name__ == "__main__":
    _self_test()